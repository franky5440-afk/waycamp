"""桌面營地的隊伍：一個對話一位隊員（handoff/PLAN-旅人營地-v1.md §1）。"""
import hashlib
import math
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from collector import session_context

JOBS = ("scholar", "warrior", "hunter", "cleric", "merchant", "thief", "apothecary", "dancer")

RECENT_SECONDS = 2 * 60 * 60
ACTIVE_SECONDS = 5 * 60
MIN_MEMBERS = 3
MAX_MEMBERS = 8
# 每 30 秒跑一次，讀檔量要有上限：兩小時內的對話最多收這麼多，
# 為了補位最多再打開這麼多個舊檔（沒對話過的與 SDK 的檔不算人，要往下找）
MAX_ROWS = 64
MAX_OLD_FILES = 40
# 記住職業的對話數上限，避免記憶檔一直長大
MAX_REMEMBERED = 100


def _row_id(path: Path) -> str:
    """用雜湊：id 要穩定，又不能把本機路徑帶進 state.json。"""
    return hashlib.sha256(str(path).encode("utf-8", "surrogateescape")).hexdigest()[:16]


def _main_candidates(projects_dir: Path, dispatch_dir):
    """只留主對話，由新到舊；子代理的活動時間算進它的主對話。

    主對話等子代理時自己的檔不會更新，只看主檔會把正在派工的人當成休息。
    """
    mains, latest = [], {}
    for item in session_context._candidates(projects_dir, None, dispatch_dir):
        mtime, path, project_dir, is_dispatch = item
        parts = () if is_dispatch else path.relative_to(project_dir).parts
        if "subagents" in parts:
            session = parts[:parts.index("subagents")]
            if session:
                main = project_dir.joinpath(*session[:-1], session[-1] + ".jsonl")
                latest[main] = max(mtime, latest.get(main, 0))
        else:
            mains.append(item)
    mains = [(max(m, latest.get(path, 0)), path, project, dispatch)
             for m, path, project, dispatch in mains]
    return sorted(mains, key=lambda item: item[0], reverse=True)


def collect(projects_dir, dispatch_dir=None, settings=None) -> List[Dict[str, Any]]:
    """回傳帶 id 的對話列，由新到舊：兩小時內全部，不足 3 個就補最近的。"""
    now = time.time()
    rows: List[Dict[str, Any]] = []
    old_opened = 0
    names: Dict[Path, str] = {}
    for mtime, path, project_dir, is_dispatch in _main_candidates(
            Path(projects_dir), dispatch_dir):
        if len(rows) >= MAX_ROWS:
            break
        recent = now - mtime <= RECENT_SECONDS
        if not recent and (len(rows) >= MIN_MEMBERS or old_opened >= MAX_OLD_FILES):
            break
        if not recent:
            old_opened += 1
        row = session_context._session_row(mtime, path, project_dir, is_dispatch, names)
        if row is None:
            continue
        row["id"] = _row_id(path)
        row["session_id"] = path.stem  # 只拿來跟 Herdr 對照，不寫進任何輸出
        row["compact_window"] = session_context.compact_window(
            row["model"], row["context_window"], settings)
        rows.append(row)
    return rows


def _age(row: Dict[str, Any], now: datetime) -> float:
    try:
        return (now - datetime.fromisoformat(row["last_active_at"])).total_seconds()
    except (KeyError, ValueError, TypeError):
        return float("inf")


def _hp(row: Dict[str, Any]) -> Optional[int]:
    """離自動壓縮還剩幾 %；對方已經算好的直接用。"""
    if "hp" in row:
        return row["hp"]
    percent, tokens, window = (row.get(k) for k in ("percent", "tokens", "compact_window"))
    if window and percent is not None:
        percent = tokens / window * 100
    if (isinstance(percent, bool) or not isinstance(percent, (int, float))
            or not math.isfinite(percent)):
        return None
    return max(0, min(100, round(100 - percent)))


def _peer_rows(peer: Optional[Dict[str, Any]], remotes: List[str]) -> List[Dict[str, Any]]:
    """替另一台電腦的對話補上 id、host 與這台 Herdr 看到的位址。"""
    if not peer or not peer.get("ok"):
        return []
    label = peer.get("label") or ""
    if peer.get("party"):
        rows = []
        for m in peer["party"]:
            # 對方只知道自己的位址；這台的 Herdr 會多一段機器名，兩台同名就不猜
            seen_as = [r for r in remotes if r.split("/")[-1] == m["address"]]
            key = f"{label}\0{m['id']}"
            rows.append(dict(m, host=label, address=seen_as[0] if len(seen_as) == 1 else None,
                             id="peer-" + hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()[:16]))
        return rows
    # 對方還是舊版，只有 sessions
    seen: Dict[str, int] = {}
    rows = []
    for session in peer.get("sessions") or []:
        project = session.get("project")
        # 對方沒有給對話識別，只能用專案名加序號區分
        seen[project] = seen.get(project, 0) + 1
        key = f"{label}\0{project}\0{seen[project]}"
        window = session_context.compact_window(session.get("model"), session.get("context_window"))
        rows.append(dict(session, host=label, compact_window=window,
                         id="peer-" + hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()[:16]))
    return rows


def _select(rows: List[Dict[str, Any]], peer: Optional[Dict[str, Any]], remotes: List[str],
            now: datetime) -> Tuple[List[Dict[str, Any]], int]:
    """挑出上場的人，回傳（名單, 沒列出的人數）。本機優先佔位。"""
    local = sorted(rows, key=lambda r: _age(r, now))
    eligible = [r for r in local if _age(r, now) <= RECENT_SECONDS]
    remote = sorted((r for r in _peer_rows(peer, remotes) if _age(r, now) <= RECENT_SECONDS),
                    key=lambda r: _age(r, now))
    # 排序後兩小時內的在前面，所以補位就是接著往下拿
    shortage = MIN_MEMBERS - len(eligible) - len(remote)
    if shortage > 0:
        eligible = local[:len(eligible) + shortage]
    everyone = eligible + remote
    chosen = {r["id"] for r in everyone[:MAX_MEMBERS]}
    # 新隊員照傳入順序就座，不照活動時間
    order = [r for r in rows if r["id"] in chosen]
    order += [r for r in everyone[:MAX_MEMBERS] if r.get("host") is not None]
    return order, len(everyone) - len(order)


def build(rows: List[Dict[str, Any]], peer: Optional[Dict[str, Any]], now: datetime,
          memory: Any, links: Optional[Dict[str, Dict[str, str]]] = None
          ) -> Tuple[List[Dict[str, Any]], int, Dict[str, Any]]:
    """回傳（隊員, 沒列出的人數, 要存起來的記憶）。"""
    memory = memory if isinstance(memory, dict) else {}
    old_order = memory.get("order")
    old_order = [i for i in old_order if isinstance(i, str)] if isinstance(old_order, list) else []
    old_jobs = memory.get("jobs")
    old_jobs = {k: v for k, v in old_jobs.items() if v in JOBS} if isinstance(old_jobs, dict) else {}

    links = links or {}
    selected, more = _select(rows, peer, links.get("remotes", []), now)
    by_id = {r["id"]: r for r in selected}

    # 站位：留下的人不動，新人先填離開者的空位
    newcomers = [i for i in by_id if i not in old_order]
    order = []
    for seat in old_order:
        if seat in by_id and seat not in order:
            order.append(seat)
        elif newcomers:
            order.append(newcomers.pop(0))
    order += newcomers

    addresses = {i: r.get("address") or links.get("addresses", {}).get(r.get("session_id"))
                 for i, r in by_id.items()}
    # 名冊有的照名冊，可以重複
    named = {i: links["jobs"][a] for i, a in addresses.items() if a in links.get("jobs", {})}
    borrowed = memory.get("borrowed")
    borrowed = [i for i in borrowed if isinstance(i, str)] if isinstance(borrowed, list) else []

    # 職業：上一輪就在場的人先保住，回鍋的人被占用才換；
    # 上一輪借用名冊職業的排在自己分配的後面，名冊消失時才不會擠掉別人
    jobs: Dict[str, str] = dict(named)
    own: Dict[str, str] = {}
    for member in sorted(order, key=lambda i: (i not in old_order, i in borrowed)):
        if member in named:
            continue
        job = old_jobs.get(member)
        if job is None or job in own.values():
            free = [j for j in JOBS if j not in own.values()]
            unnamed = [j for j in free if j not in named.values()] or free
            # 盡量不拿別人用過的職業，離隊的人回來才接得回去
            job = next((j for j in unnamed if j not in old_jobs.values()), unnamed[0])
        jobs[member] = own[member] = job

    members = []
    for member in order:
        row = by_id[member]
        members.append({
            "id": member,
            "project": row.get("project"),
            "job": jobs[member],
            "hp": _hp(row),
            "state": "active" if _age(row, now) <= ACTIVE_SECONDS else "idle",
            "last_active_at": row.get("last_active_at"),
            "host": row.get("host"),
            "address": addresses[member],
            "status": row.get("status") or links.get("status", {}).get(row.get("session_id")),
        })

    # 在場的排到最後，超過上限時先忘掉最久沒出現的
    remembered = {k: v for k, v in old_jobs.items() if k not in jobs}
    remembered.update(jobs)
    remembered = dict(list(remembered.items())[-MAX_REMEMBERED:])
    return members, more, {"order": order, "jobs": remembered, "borrowed": list(named)}
