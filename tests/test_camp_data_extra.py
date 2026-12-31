"""B 包補充：契約沒涵蓋的邊界。"""
import json
import os
from datetime import datetime, timedelta, timezone

from collector import main, party, session_context

TW = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 31, 12, 0, tzinfo=TW)


def _isolate(tmp_path, monkeypatch):
    state_dir = tmp_path / "cache"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(main, "STATE_DIR", state_dir)
    monkeypatch.setattr(main, "STATE_FILE", state_dir / "state.json")
    monkeypatch.setattr(main, "DISPATCH_DIR", tmp_path / "none")
    return state_dir


def _write(path, minutes, usage=True, extra=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"type": "assistant", "message": {"usage": {"input_tokens": 1}}} if usage else {"type": "user"}
    record.update(extra or {})
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    ts = datetime.now(TW).timestamp() - minutes * 60
    os.utime(path, (ts, ts))


def test_節流窗口內的舊資料仍標明是舊的(tmp_path, monkeypatch):
    """抓失敗後下一輪走快取，不能因此把舊數字當成新的拿去預估。"""
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(main.usage_api, "read_access_token", lambda *a, **k: "fake-token-for-test")
    main._save_api_cache({"limits": []}, rate_limited=False)
    cache_file = main._api_cache_path()
    cache = json.loads(cache_file.read_text())
    cache["fetched_at"] = 0
    cache_file.write_text(json.dumps(cache))

    def boom(token, timeout=20):
        raise RuntimeError("連不上")

    monkeypatch.setattr(main.usage_api, "fetch", boom)
    first = main.fetch_usage_throttled()
    assert first[1] and main.fetch_usage_throttled() == first

    monkeypatch.setattr(main.usage_api, "fetch", lambda *a, **k: {"limits": []})
    cache = json.loads(cache_file.read_text())
    cache["fetched_at"] = 0
    cache_file.write_text(json.dumps(cache))
    main.fetch_usage_throttled()
    assert main.fetch_usage_throttled()[1] is None, "抓成功之後舊資料標記要清掉"


def test_collect_不打開子代理檔且補位的舊檔有上限(tmp_path, monkeypatch):
    proj = tmp_path / "-Users-u-Claude-demo"
    for i in range(5):
        _write(proj / "s1" / "subagents" / f"agent-{i}.jsonl", 1)
    for i in range(party.MAX_OLD_FILES + 20):
        _write(proj / f"empty{i}.jsonl", 300 + i, usage=False)
    opened = []
    real = session_context._scan_session_file

    def spy(path, dispatch=False):
        opened.append(path)
        return real(path, dispatch=dispatch)

    monkeypatch.setattr(session_context, "_scan_session_file", spy)
    assert party.collect(tmp_path) == []
    assert len(opened) == party.MAX_OLD_FILES
    assert not any("subagents" in p.parts for p in opened)


def test_collect_的_id_跨次呼叫不變(tmp_path):
    _write(tmp_path / "-Users-u-Claude-demo" / "s1.jsonl", 1)
    assert party.collect(tmp_path)[0]["id"] == party.collect(tmp_path)[0]["id"]


def _row(i, minutes=1):
    return {"id": f"s{i}", "project": "p", "percent": 1.0,
            "last_active_at": (NOW - timedelta(minutes=minutes)).isoformat()}


def test_新人填離開者的空位其他人不動():
    _, _, mem = party.build([_row(1), _row(2), _row(3)], None, NOW, {})
    members, _, _ = party.build([_row(1), _row(3), _row(4)], None, NOW, mem)
    assert [m["id"] for m in members] == ["s1", "s4", "s3"]


def test_另一台的_id_跨次呼叫不變():
    peer = {"label": "筆電", "ok": True, "sessions": [{k: v for k, v in _row(9).items() if k != "id"}]}
    first = party.build([], peer, NOW, {})[0][0]["id"]
    assert party.build([], peer, NOW + timedelta(seconds=30), {})[0][0]["id"] == first


def test_隊伍計算失敗只記錯誤且壞掉的記憶檔會重來(tmp_path, monkeypatch):
    state_dir = _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(main, "fetch_usage_throttled", lambda: (None, "測試"))
    _write(tmp_path / ".claude" / "projects" / "-Users-u-Claude-demo" / "s1.jsonl", 1)
    state_dir.mkdir(parents=True)
    (state_dir / "party_jobs.json").write_text("{壞掉", encoding="utf-8")
    assert main.main() == 0
    state = json.loads((state_dir / "state.json").read_text(encoding="utf-8"))
    assert [m["job"] for m in state["party"]] == ["scholar"]
    assert len(state["daily"]) == 7

    def boom(*a, **k):
        raise RuntimeError("壞了")

    monkeypatch.setattr(main.party, "collect", boom)
    assert main.main() == 0
    state = json.loads((state_dir / "state.json").read_text(encoding="utf-8"))
    assert state["party"] == [] and state["party_more"] == 0 and state["sessions"]
    assert any("隊伍計算失敗" in e for e in state["errors"])


def test_子代理在忙時主對話也算活動中(tmp_path):
    """主對話等子代理時自己的檔不會更新；派工中的人不該顯示成休息、更不該離隊。"""
    import os
    import time
    d = tmp_path / "-Users-u-Claude-demo"
    sub = d / "main" / "subagents" / "deep"
    sub.mkdir(parents=True)
    line = json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": 9}}}) + "\n"
    old = time.time() - 3 * 3600
    for name in ("main", "x1", "x2", "x3"):
        (d / f"{name}.jsonl").write_text(line, encoding="utf-8")
        os.utime(d / f"{name}.jsonl", (old, old))
    os.utime(d / "main.jsonl", (old - 999, old - 999))
    (sub / "agent-1.jsonl").write_text(line, encoding="utf-8")
    rows = party.collect(tmp_path)
    assert len(rows) == 3
    age = datetime.now(TW) - datetime.fromisoformat(rows[0]["last_active_at"])
    assert age < timedelta(minutes=1)
    assert rows[0]["id"] == party._row_id(d / "main.jsonl")


def test_另一台的人也算進最少三位():
    from tests.test_camp_data import _build, _peer, _row
    members, _, _ = _build([_row(1, 1), _row(2, 300)], _peer(2))
    assert [m["host"] for m in members].count(None) == 1 and len(members) == 3


def test_回鍋的人搶不走在場者的職業():
    from tests.test_camp_data import _build, _row
    memory = {"order": ["s2"], "jobs": {"s1": "thief", "s2": "thief"}}
    members, _, _ = _build([_row(1, 1), _row(2, 1), _row(3, 1)], memory=memory)
    jobs = {m["id"]: m["job"] for m in members}
    assert jobs["s2"] == "thief" and len(set(jobs.values())) == 3
