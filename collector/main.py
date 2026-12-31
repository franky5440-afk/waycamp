"""組裝 state.json 並寫到 ~/.cache/claude-usage-widget/state.json（權限 0600）。"""
import json
import os
import time
import sys
import fcntl
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

# 允許直接執行 python collector/main.py
sys.path.insert(0, str(Path(__file__).parent.parent))

from collector import usage_api, transcript_scan, pricing, history, session_context, peer
from collector import daily, forecast, herdr, other_tools, party, report

STATE_DIR = Path.home() / ".cache" / "claude-usage-widget"
STATE_FILE = STATE_DIR / "state.json"
ASSETS_DIR = Path(__file__).resolve().parent.parent / "widget" / "claude-usage.widget" / "assets"
DISPATCH_DIR = (Path.home() / "Library" / "Application Support" / "Claude"
                / "local-agent-mode-sessions")

TW = timezone(timedelta(hours=8))


def _now_iso() -> str:
    """取得當下台灣時間的 ISO 字串。"""
    return datetime.now(TW).isoformat()


def _default_state() -> Dict[str, Any]:
    """回傳預設的空 state 結構。"""
    return {
        "schema_version": 1,
        "generated_at": _now_iso(),
        "ok": False,
        "errors": [],
        "limits": [],
        "cost": {
            "today_usd": 0.0,
            "week_usd": 0.0,
            "pricing_version": "unknown",
            "by_model": [],
        },
        "projects": [],
        "sessions": [],
        "peer": None,
        "daily": [],
        "party": [],
        "party_more": 0,
        "tools": [],
        "totals": {
            "today_tokens": 0,
            "today_by_model": {},
        },
    }


def _merge_price_tiers(per_model: Dict[str, float]) -> Dict[str, float]:
    """把同一模型不同價格層的金額相加（key 取「#」前面）。"""
    merged: Dict[str, float] = {}
    for key, usd in per_model.items():
        name = key.split("#", 1)[0]
        merged[name] = merged.get(name, 0.0) + usd
    return merged


def build_state(api_result: Optional[Dict[str, Any]], api_error: Optional[str],
                scan_result: Optional[Dict[str, Any]], scan_error: Optional[str],
                sessions: Optional[List[Dict[str, Any]]] = None,
                peer: Optional[Dict[str, Any]] = None,
                now: Optional[datetime] = None,
                days: Optional[Dict[str, Any]] = None,
                party: Optional[List[Dict[str, Any]]] = None,
                party_more: int = 0,
                tools: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """產生符合 SPEC §4.1 的 state dict。

    ⚠️ 任何一邊失敗，其餘欄位仍須存在（可為空陣列 / null），
    且必須可以被 json.dumps 序列化。
    """
    state = _default_state()
    if now is None:
        now = datetime.now(TW)

    errors: List[str] = []

    # 處理 API 結果
    if api_error:
        errors.append(api_error)
    if api_result:
        # 有錯誤又有資料＝沿用上次的數字：照常顯示，但不拿舊數字做預估
        state["limits"] = forecast.annotate(usage_api.normalize_limits(api_result),
                                            now, stale=bool(api_error))

    # 處理掃描結果
    if scan_error:
        errors.append(scan_error)
    elif scan_result:
        totals = scan_result.get("totals", {})
        projects = scan_result.get("projects", [])

        state["totals"]["today_tokens"] = totals.get("today_tokens", 0)
        state["totals"]["today_by_model"] = totals.get("today_by_model", {})

        state["projects"] = projects

        # 計算成本（分項與總額來自同一套算法，見 SPEC §6.1）
        today_usage = totals.get("today_by_model", {})
        table = pricing.load_table()
        today_per, cost_errors = pricing.estimate_cost_by_model(today_usage, table)
        errors.extend(cost_errors)

        state["cost"]["pricing_version"] = table.get("version", "unknown")

        # 本週成本：最近 7 天（含今天）的用量換算，價格表與今日成本共用。
        # scan() 保證回傳 week_by_model；缺欄位不粉飾成假數字，
        # 降級為 None 並留一條看得懂的訊息（SPEC §4.2）。
        try:
            week_usage = totals["week_by_model"]
        except KeyError:
            errors.append("掃描結果缺少本週用量，本週成本無法計算")
            state["cost"]["week_usd"] = None
            week_per: Dict[str, float] = {}
        else:
            week_per, week_errors = pricing.estimate_cost_by_model(week_usage, table)
            for e in week_errors:
                if e not in errors:
                    errors.append(e)

        # 分模型明細：依本週金額由大到小。只列有用量且有價格的模型
        # （沒用量／沒價格的進不了分項 dict，錯誤訊息在上面照舊處理）。
        # 合計＝各列四捨五入後相加（Frank 2026-09-09 拍板），讓畫面自己加得起來；
        # 列與合計來自同一組分項，沒有金額被弄丟，只是換了取整順序。
        price_models = table.get("models", {})
        # 「模型名#long」是同一個模型的長輸入價，畫面上併回一列
        today_per = _merge_price_tiers(today_per)
        week_per = _merge_price_tiers(week_per)
        rows = []
        for model_name in set(today_per) | set(week_per):
            rows.append({
                "model": model_name,
                "label": price_models.get(model_name, {}).get("display", model_name),
                "today_usd": round(today_per.get(model_name, 0.0), 2),
                "week_usd": round(week_per.get(model_name, 0.0), 2),
            })
        # 依本週金額由大到小；平手時用 model 名當第二鍵，
        # 否則 set 迭代順序不穩定，畫面上的列會無故換位置。
        rows.sort(key=lambda r: (-r["week_usd"], r["model"]))
        state["cost"]["by_model"] = rows

        state["cost"]["today_usd"] = round(sum(r["today_usd"] for r in rows), 2)
        if state["cost"]["week_usd"] is not None:
            state["cost"]["week_usd"] = round(sum(r["week_usd"] for r in rows), 2)

        if days is not None:
            try:
                state["daily"] = daily.series(days, today_usage, now.astimezone(TW).date(), table)
            except Exception as e:
                errors.append(f"7 天走勢計算失敗: {e}")

    # 如果兩邊都成功，ok = True
    if not api_error and not scan_error:
        state["ok"] = True

    # D 區塊：collector 算好就好，desklet 只負責畫；缺資料就給空陣列
    state["sessions"] = list(sessions) if sessions is not None else []
    state["peer"] = peer
    state["party"] = list(party) if party is not None else []
    state["party_more"] = party_more
    state["tools"] = list(tools) if tools is not None else []

    state["errors"] = errors
    state["generated_at"] = _now_iso()

    return state


def _write_json(path: Path, data: Dict[str, Any]) -> None:
    _write_text(path, json.dumps(data, ensure_ascii=False, indent=2))


def _write_text(path: Path, text: str) -> None:
    """原子寫入，權限設為 0600。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
    except OSError:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def write_state(state: Dict[str, Any]) -> None:
    """將 state 寫入 state.json，權限設為 0600。"""
    _write_json(STATE_FILE, state)


def _build_party(projects_dir: Path, peer_state: Optional[Dict[str, Any]],
                 now: datetime):
    """回傳（隊員, 沒列出的人數），並更新職業與站位的記憶。"""
    memory_path = STATE_DIR / "party_jobs.json"
    try:
        with open(memory_path, encoding="utf-8") as f:
            memory = json.load(f)
    except (OSError, ValueError, RecursionError):
        memory = {}  # 沒有或壞掉就重來，頂多職業重新分配
    try:
        with open(Path.home() / ".claude" / "settings.json", encoding="utf-8") as f:
            settings = json.load(f)  # 只取自動壓縮的設定，其他內容不留
    except (OSError, ValueError, RecursionError):
        settings = None
    rows = party.collect(projects_dir, DISPATCH_DIR, settings)
    try:
        links = herdr.load()
    except Exception:
        links = None  # Herdr 只是錦上添花，壞掉就照沒有它處理
    members, more, memory = party.build(rows, peer_state, now, memory, links)
    _write_json(memory_path, memory)
    return members, more


# API 節流：SPEC §7 規定額度 API 每 5 分鐘才打一次。
# desklet 的更新間隔可以短到 10 秒，若每次都打會被回 429 Too Many Requests
# （2026-09-08 實際踩過）。所以把上次結果快取下來，時間未到就直接沿用。
API_MIN_INTERVAL_SECONDS = 300
# 被回 429 之後拉長到這個間隔才再試，避免持續撞牆
API_BACKOFF_SECONDS = 900


def _api_cache_path() -> Path:
    return STATE_DIR / "api_cache.json"


def _load_api_cache():
    """讀 API 快取。回傳 (資料, 上次抓取時間戳, 上次是否被限流, 舊資料說明)。"""
    try:
        with open(_api_cache_path()) as fh:
            c = json.load(fh)
        return (c.get("result"), float(c.get("fetched_at", 0)), bool(c.get("rate_limited")),
                c.get("stale_note"))
    except Exception:
        return None, 0.0, False, None


def _save_api_cache(result, rate_limited: bool, stale_note: Optional[str] = None) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        path = _api_cache_path()
        with open(path, "w") as fh:
            json.dump({"result": result, "fetched_at": time.time(),
                       "rate_limited": rate_limited, "stale_note": stale_note}, fh, ensure_ascii=False)
        os.chmod(path, 0o600)
    except Exception:
        pass  # 快取寫不進去不該讓整支程式失敗


def fetch_usage_throttled():
    """取得額度資料，遵守 §7 的呼叫頻率。回傳 (結果, 錯誤訊息)。"""
    cached, fetched_at, was_limited, stale_note = _load_api_cache()
    age = time.time() - fetched_at
    min_interval = API_BACKOFF_SECONDS if was_limited else API_MIN_INTERVAL_SECONDS

    if cached is not None and age < min_interval:
        # 還在節流窗口內，沿用上次結果；上次是抓失敗的話要繼續講明是舊資料
        return cached, stale_note

    token = usage_api.read_access_token()
    if not token:
        return cached, "找不到憑證檔或 accessToken"

    try:
        result = usage_api.fetch(token)
        _save_api_cache(result, rate_limited=False)
        return result, None
    except Exception as e:
        msg = str(e)
        limited = "429" in msg
        if cached is not None:
            note = "額度 API 被限流，顯示的是上次取得的資料" if limited \
                else "額度 API 呼叫失敗，顯示的是上次取得的資料"
            note = f"{note}（{msg}）"
            _save_api_cache(cached, rate_limited=limited, stale_note=note)
            return cached, note
        _save_api_cache(None, rate_limited=limited)
        return None, msg


def _write_report(cache_dir: Path, today_entry: Optional[Dict[str, Any]]) -> None:
    """產生報表頁；內容沒變就不重寫，免得每 30 秒寫一次同樣的檔。"""
    days = dict(history.load(cache_dir)["days"])
    today = datetime.now(TW).date()
    if today_entry is not None:
        # 帳本要到換日才會寫入當天，今天那扇窗得用即時掃描的數字
        days[today.isoformat()] = today_entry
    page = report.render_html(days, pricing.load_table(), today, ASSETS_DIR)
    path = Path(cache_dir) / "report.html"
    if path.exists() and path.read_text(encoding="utf-8") == page:
        os.chmod(path, 0o600)  # 舊版寫出的檔是 0644
        return
    _write_text(path, page)


def _sync_history(cache_dir: Path, projects_dir: Path,
                  dispatch_dir: Path = None,
                  today_entry: Optional[Dict[str, Any]] = None) -> List[str]:
    """更新歷史帳本與 report.html，回傳這輪要併入 state["errors"] 的訊息。"""
    errors: List[str] = []
    cache_path = Path(cache_dir)
    broken_path = cache_path / history.BROKEN_FILE
    broken_before = broken_path.exists()
    try:
        history_path = cache_path / history.HISTORY_FILE
        if not history_path.exists():
            history.rebuild(cache_dir=cache_dir, projects_dir=projects_dir,
                            dispatch_dir=dispatch_dir)
        else:
            store = history.load(cache_dir)
            if store.get("schema_version") != history.SCHEMA_VERSION:
                history.rebuild(cache_dir=cache_dir, projects_dir=projects_dir,
                                dispatch_dir=dispatch_dir)
            elif not broken_before and broken_path.exists():
                history.rebuild(cache_dir=cache_dir, projects_dir=projects_dir,
                                dispatch_dir=dispatch_dir)
        _write_report(cache_path, today_entry)
    except Exception as e:
        errors.append(f"歷史報表產生失敗: {e}")
    if not broken_before and broken_path.exists():
        try:
            history.rebuild(cache_dir=cache_dir, projects_dir=projects_dir,
                            dispatch_dir=dispatch_dir)
            _write_report(cache_path, today_entry)
        except Exception as e:
            errors.append(f"歷史報表產生失敗: {e}")
        errors.append(
            "歷史帳本檔案損毀，已另存為 history.json.broken 並重新補建")
    return errors


def main() -> int:
    """主程式入口。"""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    lock_file = open(STATE_DIR / "collector.lock", "w")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock_file.close()
        return 0

    api_result = None
    api_error = None
    scan_result = None
    scan_error = None

    # 取得額度資料（有節流，見 fetch_usage_throttled）
    api_result, api_error = fetch_usage_throttled()

    # 掃描逐字稿
    cache_dir = STATE_DIR
    projects_dir = Path.home() / ".claude" / "projects"
    try:
        scan_result = transcript_scan.scan(cache_dir=cache_dir, projects_dir=projects_dir,
                                           dispatch_dir=DISPATCH_DIR)
    except Exception as e:
        scan_error = f"逐字稿掃描失敗: {e}"

    # D 區塊：單一 session 的 context 佔用（SPEC §10）。附加產物，
    # 失敗只記進 errors，不讓整支掛掉（SPEC §4.2）。
    # 不設窗口：session idle 之後照樣常駐顯示（Frank 2026-09-21）。
    sessions: List[Dict[str, Any]] = []
    session_error: Optional[str] = None
    try:
        sessions = session_context.active_sessions(projects_dir, window_minutes=None,
                                                  dispatch_dir=DISPATCH_DIR)
    except Exception as e:
        session_error = f"活動 session 掃描失敗：{e}"

    # 組裝 state
    peer_state = None
    config = None
    try:
        config = peer.load_config(Path.home() / ".config" / "claude-usage-widget"
                                  / "peer.json")
        if config is not None:
            peer_state = peer.fetch_peer(config)
    except Exception:
        if config is not None:
            peer_state = {"label": config.get("label", ""), "ok": False,
                          "sessions": [], "error": "讀取對方資料時發生錯誤",
                          "generated_at": None}
    # 歷史週報：帳本不存在就先全量補建一次，之後每次更新報表。
    # 週報是附加產物，失敗只記進 errors，不影響 state 主體與結束碼。
    # 要排在組裝 state 之前，第一次執行的 7 天走勢才有帳本可讀。
    extra_errors = [] if session_error is None else [session_error]
    today_entry = None
    if scan_result is not None:
        today_entry = {"by_model": scan_result["totals"]["today_by_model"],
                       "projects": {p["name"]: p["tokens"] for p in scan_result["projects"]}}
    extra_errors.extend(_sync_history(cache_dir, projects_dir, dispatch_dir=DISPATCH_DIR,
                                      today_entry=today_entry))

    days = None
    try:
        days = history.load(cache_dir)["days"]
    except Exception as e:
        extra_errors.append(f"讀取歷史帳本失敗: {e}")

    now = datetime.now(TW)
    members: List[Dict[str, Any]] = []
    party_more = 0
    try:
        members, party_more = _build_party(projects_dir, peer_state, now)
    except Exception as e:
        extra_errors.append(f"隊伍計算失敗: {e}")

    tools: List[Dict[str, Any]] = []
    try:
        tools, tool_errors = other_tools.collect(home=Path.home(), cache_dir=cache_dir, now=now)
        extra_errors.extend(tool_errors)
    except Exception as e:
        extra_errors.append(f"其他工具的額度讀取失敗: {e}")

    state = build_state(api_result, api_error, scan_result, scan_error,
                        sessions=sessions, peer=peer_state, now=now, days=days,
                        party=members, party_more=party_more, tools=tools)
    state["errors"].extend(extra_errors)
    write_state(state)

    return 0


if __name__ == "__main__":
    exit(main())
