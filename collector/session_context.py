"""單一 session 的 context 佔用（SPEC §10／§11）。

讀 ~/.claude/projects/**/*.jsonl，但不走增量掃描那條路：
這裡要的是「最後一則的當下值」，不是全部歷史的累加。

契約以 tests/test_session_context.py 為準，函式簽章不得更動。
"""
import json
import os
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from collector import transcript_scan

# 沒有 [1m] 標記時的預設 context window
DEFAULT_CONTEXT_WINDOW = 200_000
LONG_CONTEXT_WINDOW = 1_000_000
# 原生就是 1M、Claude Code 不會加 [1m] 標記的模型（SPEC §11.1）
NATIVE_1M_MODELS = ("claude-fable-5", "claude-opus-5", "claude-haiku-5", "claude-sonnet-5",
                    "claude-opus-4-8", "claude-opus-4-7", "claude-opus-4-6", "claude-sonnet-4-6")

# 這些模型在 1M 容量下，預設約 40 萬就會自動壓縮；4.6 要到容量上限才壓
# https://code.claude.com/docs/en/model-config （2026-12-31 查）
AUTO_COMPACT_MODELS = tuple(m for m in NATIVE_1M_MODELS if not m.endswith("-4-6"))
AUTO_COMPACT_WINDOW = 400_000
MIN_COMPACT_WINDOW = 100_000

# 台灣時間（SPEC §4.1：時間欄位進 state 之前就換算完）
TW = timezone(timedelta(hours=8))

# 效能硬約束（SPEC §10.3）：只讀檔頭與檔尾各這麼多，不要整檔讀進記憶體
HEAD_BYTES = 256 * 1024
TAIL_BYTES = 256 * 1024
# 檔尾被大圖塞滿、找不到用量時，最多往前找這麼多
MAX_TAIL_BYTES = 16 * 1024 * 1024


def context_tokens(usage: Dict[str, Any]) -> int:
    """算出這一輪送進模型的 context 長度。

    ＝ input_tokens + cache_read_input_tokens + cache_creation_input_tokens
    output_tokens 不算（它要到下一輪才進 context）。
    """
    return ((usage.get("input_tokens") or 0)
            + (usage.get("cache_read_input_tokens") or 0)
            + (usage.get("cache_creation_input_tokens") or 0))


def compact_window(model: Optional[str], context_window: Optional[int],
                   settings: Any = None) -> Optional[int]:
    """這個對話用到多少 token 會自動壓縮。settings 是 ~/.claude/settings.json 的內容。"""
    if model is None or context_window is None:
        return None
    settings = settings if isinstance(settings, dict) else {}
    per_model = settings.get("modelSettings")
    entry = per_model.get(model.replace("[1m]", "")) if isinstance(per_model, dict) else None
    # 個別模型的設定優先於整體設定
    for source in (entry, settings):
        value = source.get("autoCompactWindow") if isinstance(source, dict) else None
        if value == "auto":
            break
        if type(value) is int and value >= MIN_COMPACT_WINDOW:
            return min(value, context_window)
    if model.startswith(AUTO_COMPACT_MODELS):
        return min(AUTO_COMPACT_WINDOW, context_window)
    return context_window


def _read_relevant_lines(path: Path) -> Tuple[List[str], List[str]]:
    """只讀檔頭與檔尾各數百 KB，回傳（檔頭各行, 檔尾各行）；小檔整份算檔尾。

    中間沒讀到的部分直接跳過；頭尾交界處切半的行會丟掉，不拿半行去解析。
    """
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        if size <= HEAD_BYTES + TAIL_BYTES:
            # 小檔：一次讀完（本來就不大，不算全量掃描）
            head, tail = b"", f.read()
        else:
            head = f.read(HEAD_BYTES)
            # 頭部多補到行尾，避免最後一行是半行
            head += f.readline(65536)
            f.seek(size - TAIL_BYTES)
            tail = f.read()
            # 尾部丟掉開頭的半行
            nl = tail.find(b"\n")
            if nl != -1:
                tail = tail[nl + 1:]
    return (head.decode("utf-8", errors="replace").splitlines(),
            tail.decode("utf-8", errors="replace").splitlines())


def _main_usage(obj: Dict[str, Any], dispatch: bool) -> Optional[Dict[str, Any]]:
    """一筆紀錄若是主線的 assistant 回覆就回傳 usage，否則 None。"""
    # CLI 子代理與 Dispatch tool call 都不混進主線 context。
    if (obj.get("type") != "assistant" or obj.get("isSidechain")
            or (dispatch and obj.get("parent_tool_use_id") is not None)):
        return None
    message = obj.get("message")
    usage = message.get("usage") if isinstance(message, dict) else None
    return usage if isinstance(usage, dict) else None


def _find_usage_backwards(path: Path, dispatch: bool) -> Optional[Dict[str, Any]]:
    """檔尾沒有主線用量時往前找最後一則。只在這種情況才呼叫，每次把範圍放大四倍。"""
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        window = TAIL_BYTES
        while window < min(size, MAX_TAIL_BYTES):
            window = min(window * 4, size, MAX_TAIL_BYTES)
            f.seek(size - window)
            lines = f.read(window).split(b"\n")
            if window < size:
                lines = lines[1:]  # 開頭的半行
            for raw in reversed(lines):
                if b'"usage"' not in raw:
                    continue
                try:
                    obj = json.loads(raw.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    continue
                usage = _main_usage(obj, dispatch) if isinstance(obj, dict) else None
                if usage is not None:
                    return usage
    return None


def _model_from_record(obj: Dict[str, Any], dispatch: bool) -> Optional[str]:
    """一筆紀錄若是 model 宣告就回傳 modelId，否則 None。

    CLI 看 attachment.type=="model"；Dispatch 另看 system 行的 model。
    """
    record_type = obj.get("type")
    if dispatch and record_type == "system":
        model = obj.get("model")
        return model if isinstance(model, str) and model else None
    if record_type == "attachment":
        attachment = obj.get("attachment")
        if not isinstance(attachment, dict) or attachment.get("type") != "model":
            return None
        identity = attachment.get("identity")
        if not isinstance(identity, dict):
            return None
        mid = identity.get("modelId")
        return mid if isinstance(mid, str) and mid else None
    return None


def _scan_middle_for_model(path: Path, dispatch: bool) -> Optional[str]:
    """補掃頭尾沒讀到的中間段，只找 model 宣告，回傳最後一筆。

    只在頭尾都找不到 modelId 時才呼叫。逐塊讀、先用位元組比對篩行，
    只有可能是 model 宣告的行才做 json 解析，不把整段載進記憶體。
    """
    needle = b'"model"' if dispatch else b'"modelId"'
    found: Optional[str] = None

    def check(raw: bytes) -> None:
        nonlocal found
        if needle not in raw:
            return
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace"))
        except (json.JSONDecodeError, ValueError, RecursionError):
            return
        if isinstance(obj, dict):
            mid = _model_from_record(obj, dispatch)
            if mid is not None:
                found = mid

    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        if size <= HEAD_BYTES + TAIL_BYTES:
            return None  # 小檔已整份讀過
        f.seek(HEAD_BYTES)
        f.readline(65536)  # 跨頭部邊界的那一行，頭部已經讀過
        end = size - TAIL_BYTES
        carry = b""
        while f.tell() < end:
            chunk = f.read(min(1024 * 1024, end - f.tell()))
            if not chunk:
                break
            lines = (carry + chunk).split(b"\n")
            carry = lines.pop()
            for raw in lines:
                check(raw)
        # 跨尾部邊界的那一行，尾部會把它當半行丟掉，這裡補讀到行尾
        check(carry + f.readline())
    return found


def _scan_session_file(path: Path, dispatch: bool = False) -> Tuple[Optional[Dict[str, Any]], Optional[str], bool]:
    """掃一個逐字稿檔，回傳（最後一則主線 usage；最後一筆 modelId；是否為 SDK session）。

    modelId 以最後出現的那一筆為準（session 中途可能 /model 換過）。
    查不到 modelId 就回 None，不准拿別的數字頂替（SPEC §10.1）。
    """
    last_usage: Optional[Dict[str, Any]] = None
    model_id: Optional[str] = None
    sdk_session = False
    head, tail = _read_relevant_lines(path)
    for index, line in enumerate(head + tail):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except (json.JSONDecodeError, ValueError, RecursionError):
            continue
        if not isinstance(obj, dict):
            continue
        if (not dispatch and isinstance(obj.get("entrypoint"), str)
                and obj["entrypoint"].startswith("sdk-")):
            sdk_session = True
        if obj.get("type") == "assistant":
            # 檔頭那段是很久以前的用量，不能當成現在的
            if index >= len(head):
                last_usage = _main_usage(obj, dispatch) or last_usage
        else:
            mid = _model_from_record(obj, dispatch)
            if mid is not None:
                model_id = mid
    if last_usage is None:
        last_usage = _find_usage_backwards(path, dispatch)
    if model_id is None:
        # 頭尾都沒有才補掃中間；頭尾有就以頭尾為準（檔尾最新，中間不得蓋掉）
        model_id = _scan_middle_for_model(path, dispatch)
    return last_usage, model_id, sdk_session


def _candidates(projects_dir: Path, window_minutes: Optional[int],
                dispatch_dir: Path = None) -> List[Tuple[float, Path, Any, bool]]:
    """只靠 mtime 列出逐字稿，由新到舊：（mtime, 檔案, 專案目錄或名稱, 是否 Dispatch）。"""
    projects_dir = Path(projects_dir)
    if not projects_dir.exists() and (dispatch_dir is None or not Path(dispatch_dir).exists()):
        return []

    # 先用 os.stat 的 mtime 篩掉窗口外的檔：篩掉的檔連 open 都不准開（SPEC §3）
    now = time.time()
    window_seconds = None if window_minutes is None else window_minutes * 60
    candidates: List[Tuple[float, Path, Any, bool]] = []
    try:
        project_dirs = list(projects_dir.iterdir()) if projects_dir.exists() else []
    except OSError:
        project_dirs = []
    for proj_dir in project_dirs:
        if not proj_dir.is_dir():
            continue
        try:
            session_files = list(proj_dir.rglob("*.jsonl"))
        except OSError:
            continue
        for session_file in session_files:
            try:
                mtime = os.stat(session_file).st_mtime
            except OSError:
                continue
            if window_seconds is not None and now - mtime > window_seconds:
                continue
            candidates.append((mtime, session_file, proj_dir, False))

    if dispatch_dir is not None:
        dispatch_dir = Path(dispatch_dir)
        if dispatch_dir.exists():
            try:
                dispatch_files = transcript_scan.dispatch_audit_files(dispatch_dir)
                for session_file in dispatch_files:
                    try:
                        mtime = os.stat(session_file).st_mtime
                    except OSError:
                        continue
                    if window_seconds is not None and now - mtime > window_seconds:
                        continue
                    is_child = (session_file.parent.name.startswith("local_")
                                and not session_file.parent.name.startswith("local_ditto_"))
                    candidates.append((mtime, session_file,
                                       "Dispatch 子任務" if is_child else "Dispatch",
                                       True))
            except OSError:
                pass

    # 依最近活動由新到舊
    candidates.sort(key=lambda item: item[0], reverse=True)

    return candidates


def _session_row(mtime: float, session_file: Path, project_dir: Any, is_dispatch: bool,
                 names: Dict[Path, str]) -> Optional[Dict[str, Any]]:
    """打開一個逐字稿組成一列；不該列入就回 None。names 是專案名的暫存。"""
    try:
        last_usage, model_id, sdk_session = _scan_session_file(
            session_file, dispatch=is_dispatch)
    except OSError:
        # 單一檔案讀不到就跳過，不讓整批掛掉
        return None
    if last_usage is None:
        # 還沒對話的 session 沒有數字可顯示，不列入
        return None
    if sdk_session:
        # Agent SDK／claude -p 的短命 session 不列入，也不佔 limit。
        return None
    tokens = context_tokens(last_usage)
    if model_id is None:
        context_window = None
        percent = None
    elif "[1m]" in model_id or model_id.startswith(NATIVE_1M_MODELS):
        context_window = LONG_CONTEXT_WINDOW
        percent = round(tokens / context_window * 100, 1)
    else:
        context_window = DEFAULT_CONTEXT_WINDOW
        percent = round(tokens / context_window * 100, 1)
    # 專案名與 C 區塊（專案排行）共用同一套反解，畫面上不得出現兩種名字
    if is_dispatch:
        project = project_dir
    else:
        if project_dir not in names:
            names[project_dir] = transcript_scan.project_name(project_dir)
        project = names[project_dir]
    return {
        "project": project,
        "tokens": tokens,
        "context_window": context_window,
        "percent": percent,
        "model": model_id,
        "last_active_at": datetime.fromtimestamp(mtime, tz=TW).isoformat(),
    }


def active_sessions(projects_dir: Path, window_minutes: Optional[int] = 5,
                    limit: int = 3, dispatch_dir: Path = None) -> List[Dict[str, Any]]:
    """回傳窗口內還在活動的 session，依最近活動由新到舊，最多 limit 條。
    window_minutes 為 None 時不設窗口：idle 多久都照列（Frank 2026-09-21）。

    每一條的欄位（不得增減鍵名）：
        project          str            專案短名（反解自目錄名）
        tokens           int            當下 context 佔用
        context_window   int | None     分母；查不到 modelId 時為 None
        percent          float | None   佔比，四捨五入到小數一位；分母 None 時為 None
        model            str | None     modelId 原字串
        last_active_at   str            台灣時間 ISO 字串
    """
    rows: List[Dict[str, Any]] = []
    names: Dict[Path, str] = {}
    for candidate in _candidates(Path(projects_dir), window_minutes, dispatch_dir):
        row = _session_row(*candidate, names)
        if row is None:
            continue
        rows.append(row)
        if len(rows) >= limit:
            break
    return rows
