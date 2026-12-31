"""其他工具的額度（SPEC §15）：Codex 讀本機紀錄，Antigravity 問它自己的指令。"""
import json
import math
import os
import signal
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from collector import forecast

TW = timezone(timedelta(hours=8))
AGY_PATHS = [Path("/opt/homebrew/bin/agy"), Path("/usr/local/bin/agy"), Path.home() / ".local" / "bin" / "agy"]
AGY_TIMEOUT = 10
# 沒登入時 agy 會開瀏覽器；背景程式不准跳視窗
NO_BROWSER = ["/usr/bin/sandbox-exec", "-p", '(version 1)(allow default)(deny process-exec (literal "/usr/bin/open"))(deny lsopen)'
              ] if sys.platform == "darwin" else []
AGY_INTERVAL = 600
FRESH_SECONDS = 900
CODEX_FILES = 10
CODEX_TAIL = 1024 * 1024
WEEK_MINUTES = 10080
Window = Dict[str, Any]  # {"percent", "window_minutes", "resets_at"}


def _window(used: Any, minutes: Any, resets_at: datetime) -> Optional[Window]:
    for value in (used, minutes):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None
    if used < 0 or minutes <= 0:
        return None
    return {"percent": round(used, 1), "window_minutes": minutes, "resets_at": resets_at.astimezone(TW).isoformat()}


def _row(tool: str, label: str, windows: List[Window], seen_at: Optional[str], now: datetime) -> Dict[str, Any]:
    row = {"id": tool, "label": label, "percent": None, "severity": "normal", "window_minutes": None,
           "resets_at": None, "seen_at": seen_at}
    alive = [w for w in windows if datetime.fromisoformat(w["resets_at"]) > now]
    if alive:
        row.update(max(alive, key=lambda w: w["percent"]))
    stale = seen_at is None or (now - datetime.fromisoformat(seen_at)).total_seconds() > FRESH_SECONDS
    return forecast.annotate([row], now, stale=stale)[0]


def _codex_line(line: bytes) -> Optional[Tuple[List[Window], str]]:
    if b'"token_count"' not in line:
        return None
    try:
        data = json.loads(line)
        limits = data["payload"]["rate_limits"]
        seen = datetime.fromisoformat(data["timestamp"].replace("Z", "+00:00")).astimezone(TW).isoformat()
        found = []
        for raw in (limits.get("primary"), limits.get("secondary")):
            if raw is not None:
                found.append(_window(raw["used_percent"], raw["window_minutes"],
                                     datetime.fromtimestamp(raw["resets_at"], TW)))
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError, RecursionError):
        return None  # 格式不對的行不採用，往前找
    windows = [w for w in found if w]
    return (windows, seen) if windows else None


def _codex(home: Path, now: datetime) -> Optional[Dict[str, Any]]:
    files = []
    for path in (home / ".codex" / "sessions").rglob("*.jsonl"):
        try:
            files.append((path.stat().st_mtime, path))
        except OSError:
            continue  # 剛好被刪掉
    for _, path in sorted(files, reverse=True)[:CODEX_FILES]:
        try:
            with path.open("rb") as f:
                f.seek(max(0, os.fstat(f.fileno()).st_size - CODEX_TAIL))
                lines = f.read(CODEX_TAIL).splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            found = _codex_line(line)
            if found:
                return _row("codex", "Codex", found[0], found[1], now)
    return None


def _ask_agy(agy: Path, cwd: Path) -> Optional[List[Window]]:
    """問一次額度；任何失敗都回傳 None，輸出內容不外傳。"""
    try:
        proc = subprocess.Popen(NO_BROWSER + [str(agy), "-p", "/usage", "--output-format", "json"], cwd=cwd, start_new_session=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return None
    try:
        out, _ = proc.communicate(timeout=AGY_TIMEOUT)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)  # 連它開的子行程一起收，不留孤兒
        proc.communicate()
        return None
    if proc.returncode != 0:
        return None
    try:
        windows = []
        for group in json.loads(out)["command"]["data"]["groups"]:
            for b in group["buckets"]:
                if b["window"] == "weekly":
                    windows.append(_window((1 - b["remaining_fraction"]) * 100, WEEK_MINUTES,
                                           datetime.fromisoformat(b["reset_time"].replace("Z", "+00:00"))))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None
    return [w for w in windows if w] or None


def _agy(cache_dir: Path, now: datetime) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    agy = next((p for p in AGY_PATHS if p.is_file()), None)
    if agy is None:
        return None, None
    path = cache_dir / "tools_cache.json"
    try:
        cache = json.loads(path.read_text(encoding="utf-8"))["antigravity"]
        age = (now - datetime.fromisoformat(cache["asked_at"])).total_seconds()
        row = _row("antigravity", "Antigravity", cache["windows"], cache["seen_at"], now)
        failed = cache["failed"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        cache, age = {"windows": [], "seen_at": None}, AGY_INTERVAL
    if not 0 <= age < AGY_INTERVAL:
        windows = _ask_agy(agy, cache_dir)
        failed = windows is None
        if not failed:
            cache = {"windows": windows, "seen_at": now.isoformat()}
        cache = {**cache, "asked_at": now.isoformat(), "failed": failed}
        tmp = path.with_suffix(".tmp")
        tmp.touch(mode=0o600)
        os.chmod(tmp, 0o600)
        tmp.write_text(json.dumps({"antigravity": cache}), encoding="utf-8")
        os.replace(tmp, path)
        row = _row("antigravity", "Antigravity", cache["windows"], cache["seen_at"], now)
    if not failed:
        return row, None
    return row, "Antigravity 額度查詢失敗" + ("，顯示的是上次取得的資料" if cache["seen_at"] else "")


def collect(home: Path, cache_dir: Path, now: datetime) -> Tuple[List[Dict[str, Any]], List[str]]:
    """回傳（額度列, 錯誤訊息）；沒安裝的工具不列也不報錯。"""
    agy, error = _agy(cache_dir, now)
    return [r for r in (_codex(home, now), agy) if r], [error] if error else []
