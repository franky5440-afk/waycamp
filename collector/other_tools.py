"""其他工具的額度（SPEC §15）：Codex 讀本機紀錄，Antigravity 問它自己的指令。"""
import json
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from collector import forecast

TW = timezone(timedelta(hours=8))
# 只在 macOS 查：別的系統擋不住它開瀏覽器，Linux 的 desklet 也不顯示這些額度
AGY_PATHS = [Path("/opt/homebrew/bin/agy"), Path("/usr/local/bin/agy"), Path.home() / ".local" / "bin" / "agy"
             ] if sys.platform == "darwin" else []
AGY_TIMEOUT = 10
# 沒登入時 agy 會開瀏覽器；背景程式不准跳視窗
NO_BROWSER = ["/usr/bin/sandbox-exec", "-p", '(version 1)(allow default)(deny process-exec (literal "/usr/bin/open"))(deny lsopen)'
              ] if sys.platform == "darwin" else []
AGY_INTERVAL = 600
FRESH_SECONDS = 900
CODEX_FILES = 10
CODEX_TAIL = 1024 * 1024
WEEK_MINUTES = 10080
MAX_MINUTES = 366 * 1440
Window = Dict[str, Any]  # {"percent", "window_minutes", "resets_at"}


def _window(used: Any, minutes: Any, resets_at: datetime) -> Optional[Window]:
    for value in (used, minutes):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None
    if used < 0 or not 0 < minutes <= MAX_MINUTES:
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
            if path.is_file():  # 管線之類的特殊檔一打開就會卡住
                files.append((path.stat().st_mtime, path))
        except OSError:
            continue  # 剛好被刪掉
    newest = None
    for _, path in sorted(files, reverse=True)[:CODEX_FILES]:
        try:
            with path.open("rb") as f:
                f.seek(max(0, os.fstat(f.fileno()).st_size - CODEX_TAIL))
                lines = f.read(CODEX_TAIL).splitlines()
        except OSError:
            continue
        found = next((x for x in map(_codex_line, reversed(lines)) if x), None)
        # 同時開好幾個時，最後寫入的檔不一定有最新的額度；時間都已換成台灣時間
        if found and (newest is None or _seen(found) > _seen(newest)):
            newest = found
    return _row("codex", "Codex", newest[0], newest[1], now) if newest else None


def _seen(found: Tuple[List[Window], str]) -> datetime:
    return datetime.fromisoformat(found[1])


def _agy_window(bucket: Any) -> Optional[Window]:
    """沒有資料時 agy 會省略 remaining_fraction，那一組就跳過。"""
    try:
        if bucket["window"] != "weekly":
            return None
        # Python 3.9 只讀得懂 3 或 6 位小數秒，直接去掉
        reset = re.sub(r"\.\d+", "", bucket["reset_time"]).replace("Z", "+00:00")
        return _window((1 - bucket["remaining_fraction"]) * 100, WEEK_MINUTES, datetime.fromisoformat(reset))
    except (ValueError, KeyError, TypeError, OverflowError):
        return None


def _ask_agy(agy: Path, cwd: Path) -> Optional[List[Window]]:
    """問一次額度；任何失敗都回傳 None，輸出內容不外傳。"""
    # 輸出寫到暫存檔：用管線的話，殺不到的孫行程會握著不放，讓這裡一直等
    with tempfile.TemporaryFile() as out:
        try:
            proc = subprocess.Popen(NO_BROWSER + [str(agy), "-p", "/usage", "--output-format", "json"], cwd=cwd,
                                    start_new_session=True, stdin=subprocess.DEVNULL, stdout=out,
                                    stderr=subprocess.DEVNULL)
        except OSError:
            return None
        try:
            code = proc.wait(timeout=AGY_TIMEOUT)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)  # 連它開的子行程一起收，不留孤兒
            except (ProcessLookupError, PermissionError):
                proc.kill()  # 剛好在這時結束
            proc.wait()
            return None
        if code != 0:
            return None
        out.seek(0)
        try:
            groups = json.loads(out.read())["command"]["data"]["groups"]
            windows = [_agy_window(b) for group in groups for b in group["buckets"]]
        except (ValueError, KeyError, TypeError, RecursionError):
            return None
    return [w for w in windows if w] or None


def _save(path: Path, cache: Dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.touch(mode=0o600)
    os.chmod(tmp, 0o600)
    tmp.write_text(json.dumps({"antigravity": cache}), encoding="utf-8")
    os.replace(tmp, path)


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
        cache = {**cache, "asked_at": now.isoformat(), "failed": True}
        _save(path, cache)  # 先記下問過了：記不住就不問，免得每 30 秒問一次
        windows = _ask_agy(agy, cache_dir)
        failed = windows is None
        if not failed:
            cache = {**cache, "windows": windows, "seen_at": now.isoformat(), "failed": False}
            _save(path, cache)
        row = _row("antigravity", "Antigravity", cache["windows"], cache["seen_at"], now)
    if not failed:
        return row, None
    return row, "Antigravity 額度查詢失敗" + ("，顯示的是上次取得的資料" if cache["seen_at"] else "")


def collect(home: Path, cache_dir: Path, now: datetime) -> Tuple[List[Dict[str, Any]], List[str]]:
    """回傳（額度列, 錯誤訊息）；沒安裝的工具不列也不報錯。"""
    codex = agy = None
    errors: List[str] = []
    try:
        codex = _codex(home, now)
    except Exception as e:  # 一邊壞掉不能拖累另一邊
        errors.append(f"Codex 額度讀取失敗（{type(e).__name__}）")
    try:
        agy, error = _agy(cache_dir, now)
        errors.extend([error] if error else [])
    except Exception as e:
        errors.append(f"Antigravity 額度讀取失敗（{type(e).__name__}）")
    return [r for r in (codex, agy) if r], errors
