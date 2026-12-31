"""讀 Herdr 旅人卡片的對話對應、職業名冊與 Claude 自己寫的狀態；讀不到就當作沒有。"""
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from collector import party

MAX_BYTES = 256 * 1024
HC_TIMEOUT = 2
# 位址會組進檔案路徑，只認這些字元；遠端位址多一段「機器名/」
ADDRESS = re.compile(r"(?:[A-Za-z0-9_-]{1,64}/)?[A-Za-z0-9_-]{1,64}")
SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
# 同資料夾有內含 token 的 .key 檔，只准開檔名是純數字的 json
PID_FILE = re.compile(r"([1-9][0-9]{0,9})\.json")
STATUS = {"busy": "working", "idle": "rest"}


def _valid(pattern: "re.Pattern", value: Any) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _read_json(path: Path) -> Any:
    try:
        if not path.is_file():
            return None
        with path.open("rb") as f:
            data = f.read(MAX_BYTES + 1)
        return json.loads(data) if len(data) <= MAX_BYTES else None
    except (OSError, ValueError, RecursionError):
        return None


def _terminals(home: Path) -> List[str]:
    """回傳本機正在跑 Claude Code 的終端機位址。"""
    hc = home / ".local" / "bin" / "hc"  # launchd 沒有使用者的 PATH
    if not hc.is_file():
        return []
    try:
        done = subprocess.run([str(hc), "ls", "--json"], capture_output=True, timeout=HC_TIMEOUT)
        terminals = json.loads(done.stdout)["terminals"] if done.returncode == 0 else []
    except (OSError, ValueError, RecursionError, KeyError, TypeError, subprocess.SubprocessError):
        return []
    if not isinstance(terminals, list):
        return []
    return [t["address"] for t in terminals
            if isinstance(t, dict) and t.get("agent") == "claude-code"
            and _valid(ADDRESS, t.get("address"))]


def _addresses(home: Path, traveler: Path) -> Dict[str, str]:
    found: Dict[str, str] = {}
    newest: Dict[str, float] = {}
    for address in _terminals(home):
        if "/" in address:  # 遠端的快取不在本機
            continue
        data = _read_json(traveler / "sessions" / f"{address}.json")
        if not isinstance(data, dict) or not _valid(SESSION_ID, data.get("sessionId")):
            continue
        session = data["sessionId"]
        at = data.get("updatedAt")
        at = at if isinstance(at, (int, float)) else 0
        if session not in found or at > newest[session]:
            found[session], newest[session] = address, at
    return found


def _jobs(traveler: Path) -> Dict[str, str]:
    roster = _read_json(traveler / "roster.json")
    if not isinstance(roster, dict) or roster.get("version") != 1:
        return {}
    agents = roster.get("agents")
    if not isinstance(agents, list):
        return {}
    return {a["address"]: a["job"] for a in agents
            if isinstance(a, dict) and _valid(ADDRESS, a.get("address"))
            and a.get("job") in party.JOBS}


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True


def _status(sessions: Path) -> Dict[str, str]:
    try:
        paths = sorted(sessions.iterdir())
    except OSError:
        return {}
    found: Dict[str, str] = {}
    for path in paths:
        name = PID_FILE.fullmatch(path.name)
        if not name or not _alive(int(name.group(1))):
            continue
        data = _read_json(path)
        if not isinstance(data, dict) or not _valid(SESSION_ID, data.get("sessionId")):
            continue
        raw = data.get("status")
        # 只認得這兩種，其他值（例如 shell）不猜
        if isinstance(raw, str) and raw in STATUS:
            found[data["sessionId"]] = STATUS[raw]
    return found


def load(home: Optional[Path] = None) -> Dict[str, Dict[str, str]]:
    home = Path(home) if home is not None else Path.home()
    traveler = home / ".config" / "herdr-app" / "data" / "traveler"
    return {"addresses": _addresses(home, traveler), "jobs": _jobs(traveler),
            "status": _status(home / ".claude" / "sessions")}
