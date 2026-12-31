"""B 包：用完預估、7 天走勢、隊伍（handoff/PLAN-旅人營地-v1.md §1）。"""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from collector import daily, forecast, main, party, pricing, session_context, usage_api

TW = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 31, 12, 0, tzinfo=TW)
M = "claude-opus-5-6"
JOBS = ("scholar", "warrior", "hunter", "cleric", "merchant", "thief", "apothecary", "dancer")


# --- 預估 ------------------------------------------------------------------

def _limit(kind, percent, elapsed):
    hours = 5 if kind == "session" else 168
    return {"label": "x", "kind": kind, "percent": percent, "severity": "normal", "resets_in_text": "",
            "resets_at": (NOW + timedelta(hours=hours * (1 - elapsed / 100))).isoformat()}


def _one(*a, **k):
    return forecast.annotate([_limit(*a)], NOW, **k)[0]


def test_會提早用完():
    out = _one("session", 68, 55)
    assert out["elapsed_percent"] == pytest.approx(55, abs=.1)
    assert out["forecast"] == {"status": "early", "percent_at_reset": None, "early_minutes": 57}


@pytest.mark.parametrize("kind,used,expected", [("weekly_all", 42, 72), ("weekly_scoped", 18, 31)])
def test_撐得到重置(kind, used, expected):
    f = _one(kind, used, 58)["forecast"]
    assert f["status"] == "ok" and f["early_minutes"] is None and round(f["percent_at_reset"]) == expected


def test_剛好用滿不算提早():
    f = _one("session", 50, 50)["forecast"]
    assert f["status"] == "ok" and f["percent_at_reset"] == pytest.approx(100)


def test_已經用完():
    f = _one("session", 100, 50)["forecast"]
    assert f["status"] == "early" and f["early_minutes"] == 150


UNKNOWN = {"status": "unknown", "percent_at_reset": None, "early_minutes": None}


def test_剛開始的窗口不預估但時間照給():
    assert _one("session", 30, 4.9)["forecast"] == UNKNOWN
    assert _one("session", 30, 4.9)["elapsed_percent"] == pytest.approx(4.9, abs=.1)
    assert _one("session", 3, 5.1)["forecast"]["status"] == "ok"


@pytest.mark.parametrize("change", [{"resets_at": ""}, {"resets_at": None}, {"resets_at": "亂寫"}, {"kind": "新種類"},
                                    {"resets_at": (NOW - timedelta(minutes=1)).isoformat()},
                                    {"resets_at": (NOW + timedelta(hours=9)).isoformat()}])
def test_時間無從得知(change):
    out = forecast.annotate([{**_limit("session", 50, 50), **change}], NOW)[0]
    assert out["elapsed_percent"] is None and out["forecast"] == UNKNOWN


@pytest.mark.parametrize("bad", [None, "50", True, float("nan")])
def test_百分比不是數字就不預估(bad):
    assert forecast.annotate([{**_limit("session", 50, 50), "percent": bad}], NOW)[0]["forecast"] == UNKNOWN


def test_舊資料不預估且不改動傳入物件():
    src = [_limit("session", 68, 55)]
    snapshot = json.dumps(src)
    assert forecast.annotate(src, NOW, stale=True)[0]["forecast"] == UNKNOWN
    assert json.dumps(src) == snapshot


def test_normalize_limits_帶出種類():
    out = usage_api.normalize_limits({"limits": [{"kind": "weekly_all", "percent": 1}]})
    assert out[0]["kind"] == "weekly_all"


# --- 7 天走勢 ---------------------------------------------------------------

def _usage(out):
    return {"input_tokens": 0, "output_tokens": out, "cache_creation_input_tokens": 0,
            "cache_creation_1h_input_tokens": 0, "cache_read_input_tokens": 0}


def test_固定七天由舊到新缺的補零():
    days = {"2026-12-24": {"by_model": {M: _usage(9_000_000)}}, "2026-12-25": {"by_model": {M: _usage(1_000_000)}},
            "2026-12-31": {"by_model": {M: _usage(5)}}}
    out = daily.series(days, {M: _usage(2_000_000)}, date(2026, 12, 31), pricing.load_table())
    assert [d["date"] for d in out] == [f"2026-12-{n}" for n in range(25, 32)]
    assert [d["usd"] for d in out] == [20.0, 0, 0, 0, 0, 0, 40.0], "今天以即時用量為準，不看帳本"


# --- 隊伍 ------------------------------------------------------------------

def _row(i, minutes, percent=40.0, project=None):
    return {"id": f"s{i}", "project": project or f"p{i}", "tokens": 1, "context_window": 1000000, "percent": percent,
            "model": M, "last_active_at": (NOW - timedelta(minutes=minutes)).isoformat()}


def _build(rows, peer=None, memory=None):
    return party.build(rows, peer, NOW, memory if memory is not None else {})


def test_欄位與數值():
    members, more, _ = _build([_row(1, 4, 61.6), _row(2, 6, None), _row(3, 1, 130)])
    assert more == 0
    assert members[0] == {"id": "s1", "project": "p1", "job": "scholar", "hp": 38, "state": "active",
                          "last_active_at": _row(1, 4)["last_active_at"], "host": None, "address": None, "status": None}
    assert members[1]["hp"] is None and members[1]["state"] == "idle"
    assert members[2]["hp"] == 0


def test_兩小時內全列閒置只補到三位():
    ids = lambda rows: {m["id"] for m in _build(rows)[0]}
    assert ids([_row(1, 1), _row(2, 300), _row(3, 400), _row(4, 500)]) == {"s1", "s2", "s3"}
    assert ids([_row(i, i) for i in range(1, 6)] + [_row(9, 300)]) == {"s1", "s2", "s3", "s4", "s5"}
    assert ids([_row(1, 120), _row(2, 121), _row(3, 1), _row(4, 2)]) == {"s1", "s3", "s4"}
    assert ids([]) == set()


def test_超過八位取最近的並回報人數():
    members, more, _ = _build([_row(i, i) for i in range(12, 0, -1)])
    assert {m["id"] for m in members} == {f"s{i}" for i in range(1, 9)} and more == 4
    assert sorted(m["job"] for m in members) == sorted(JOBS)


def _peer(n, minutes=1, ok=True):
    rows = [{k: v for k, v in _row(f"r{i}", minutes, project="same").items() if k != "id"} for i in range(n)]
    return {"label": "筆電", "ok": ok, "sessions": rows, "error": None, "generated_at": NOW.isoformat()}


def test_另一台電腦入隊且本機優先():
    members, more, _ = _build([_row(1, 100)], _peer(2))
    assert [m["host"] for m in members] == [None, "筆電", "筆電"]
    assert len({m["id"] for m in members}) == 3, "同名專案也要有不同的 id"
    members, more, _ = _build([_row(i, 100) for i in range(7)], _peer(3, 1))
    assert sum(m["host"] is None for m in members) == 7 and len(members) == 8 and more == 2


def test_另一台沒連上或閒置太久不入隊():
    assert len(_build([_row(1, 1)], _peer(3, ok=False))[0]) == 1
    assert len(_build([_row(1, 1)], _peer(3, minutes=121))[0]) == 1


def test_職業與站位不會因為活動順序改變():
    first, _, memory = _build([_row(1, 1), _row(2, 2), _row(3, 3)])
    memory = json.loads(json.dumps(memory))  # 會存成 JSON 再讀回來
    again, _, memory = _build([_row(3, 1), _row(4, 1.5), _row(1, 50), _row(2, 60)], memory=memory)
    assert [m["id"] for m in again] == ["s1", "s2", "s3", "s4"]
    jobs = {m["id"]: m["job"] for m in again}
    assert all(jobs[m["id"]] == m["job"] for m in first) and len(set(jobs.values())) == 4


def test_離隊再回來沿用原職業除非被占用():
    _, _, mem = _build([_row(1, 1), _row(2, 1), _row(3, 1)])
    _, _, mem = _build([_row(2, 1), _row(3, 1), _row(5, 1)], memory=mem)
    back, _, _ = _build([_row(1, 1), _row(2, 1), _row(3, 1), _row(5, 1)], memory=mem)
    assert len({m["job"] for m in back}) == 4
    only, _, _ = _build([_row(1, 1), _row(2, 1), _row(3, 1)], memory=mem)
    assert {m["id"]: m["job"] for m in only}["s1"] == "scholar"


def test_記憶檔壞掉就重來且不會無限長大():
    for junk in ([], "x", {"order": 3, "jobs": []}, {"order": [1], "jobs": {"s1": "dragon"}}):
        assert _build([_row(1, 1)], memory=junk)[0][0]["job"] in JOBS
    mem = {}
    for i in range(400):
        _, _, mem = _build([_row(i, 1)], memory=mem)
    assert len(json.dumps(mem)) < 20_000


def _session(projects, name, minutes, model="claude-opus-5-6"):
    import os
    d = projects / f"-Users-u-Claude-{name}"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{name}.jsonl"
    f.write_text(json.dumps({"type": "attachment", "attachment": {"type": "model", "identity": {"modelId": model}}}) + "\n"
                 + json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": 100_000}}}) + "\n", encoding="utf-8")
    ts = datetime.now(TW).timestamp() - minutes * 60
    os.utime(f, (ts, ts))


def test_collect_讀出兩小時內全部並補到三位(tmp_path):
    for i in range(5):
        _session(tmp_path, f"a{i}", i)
    for i in range(3):
        _session(tmp_path, f"z{i}", 300 + i)
    rows = party.collect(tmp_path)
    assert {r["project"] for r in rows} >= {f"a{i}" for i in range(5)}
    assert len({r["id"] for r in rows}) == len(rows) and all(isinstance(r["id"], str) and r["id"] for r in rows)
    assert not any("/" in r["id"] for r in rows), "id 不得帶出本機路徑"
    for i in range(5):
        (tmp_path / f"-Users-u-Claude-a{i}" / f"a{i}.jsonl").unlink()
    assert len(party.collect(tmp_path)) == 3


def test_既有_sessions_欄位不變(tmp_path):
    _session(tmp_path, "a", 1)
    assert "id" not in session_context.active_sessions(tmp_path)[0]


# --- 接線 ------------------------------------------------------------------

API = {"limits": [{"kind": "session", "percent": 68, "severity": "normal",
                   "resets_at": (NOW + timedelta(hours=2.25)).astimezone(timezone.utc).isoformat()}]}
SCAN = {"totals": {"today_tokens": 1, "today_by_model": {M: _usage(1_000_000)}, "week_by_model": {M: _usage(1_000_000)}},
        "projects": []}


def test_build_state_新欄位():
    s = main.build_state(API, None, SCAN, None, now=NOW, days={}, party=[{"id": "a"}], party_more=2)
    assert s["limits"][0]["forecast"]["early_minutes"] == 57
    assert s["daily"][-1] == {"date": "2026-12-31", "usd": 20.0} and len(s["daily"]) == 7
    assert s["party"] == [{"id": "a"}] and s["party_more"] == 2


def test_build_state_全部失敗時新欄位仍在():
    s = main.build_state(None, "壞了", None, "也壞了")
    assert s["daily"] == [] and s["party"] == [] and s["party_more"] == 0


def test_額度_API_暫時失敗時沿用上次數字(tmp_path):
    """SPEC §4.2：有上次的資料就繼續顯示並附訊息，不得整塊清空；但不拿舊資料做預估。"""
    s = main.build_state(API, "額度 API 呼叫失敗，顯示的是上次取得的資料", SCAN, None, now=NOW)
    assert s["limits"][0]["percent"] == 68 and s["limits"][0]["forecast"] == UNKNOWN
    assert s["ok"] is False and len(s["errors"]) == 1


def test_長輸入價與一般價在畫面上併成一列(monkeypatch):
    table = {"version": "t", "models": {"h": {"display": "Haiku", "output": 1.0}, "h#long": {"display": "Haiku", "output": 5.0}}}
    monkeypatch.setattr(pricing, "load_table", lambda *a: table)
    by = {"h": _usage(1_000_000), "h#long": _usage(1_000_000)}
    s = main.build_state(None, None, {"totals": {"today_tokens": 2, "today_by_model": by, "week_by_model": by}, "projects": []}, None)
    assert s["cost"]["by_model"] == [{"model": "h", "label": "Haiku", "today_usd": 6.0, "week_usd": 6.0}]
    assert s["cost"]["today_usd"] == 6.0


def test_main_跑完會寫出隊伍與職業記憶(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    state_dir = tmp_path / "cache"
    monkeypatch.setattr(main, "STATE_DIR", state_dir)
    monkeypatch.setattr(main, "STATE_FILE", state_dir / "state.json")  # 沒換掉會寫到使用者真正的 state.json
    monkeypatch.setattr(main, "DISPATCH_DIR", tmp_path / "none")
    monkeypatch.setattr(main, "fetch_usage_throttled", lambda: (None, "測試"))
    _session(tmp_path / ".claude" / "projects", "demo", 1)
    assert main.main() == 0
    s = json.loads((state_dir / "state.json").read_text(encoding="utf-8"))
    assert [m["project"] for m in s["party"]] == ["demo"] and s["party"][0]["hp"] == 75
    memory = state_dir / "party_jobs.json"
    assert memory.stat().st_mode & 0o777 == 0o600
