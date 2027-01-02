"""與 Herdr 旅人卡片同步：對話對應、職業名冊、狀態備援。沒有 Herdr 時一切照舊。

介面：
  herdr.load(home) -> {"addresses": {sessionId: address}, "jobs": {address: job}, "status": {sessionId: "working"|"blocked"|"rest"}, "remotes": [遠端位址],
                      "running": [正在跑的 sessionId]，清單讀不到是 None}
  party.build(rows, peer, now, memory, links=None)；隊員多 address、status 兩欄（沒有就是 None）
"""
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from collector import herdr, main, party

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone(timedelta(hours=8)))
JOBS = party.JOBS
EMPTY = {"addresses": {}, "jobs": {}, "status": {}, "remotes": [], "running": None}


def _hc(home, body, code=0):
    p = home / ".local" / "bin" / "hc"
    p.parent.mkdir(parents=True, exist_ok=True)
    (home / "hc.json").write_text(body if isinstance(body, str) else json.dumps(body))
    p.write_text(f'#!/bin/sh\necho "$@" >> "{home}/hc.args"\ncat "{home}/hc.json"\nexit {code}\n')
    p.chmod(0o755)


def _put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value))


def _traveler(home):
    return home / ".config/herdr-app/data/traveler"


def _term(address, agent="claude-code", status="working"):
    return {"address": address, "agent": agent, "state": "live", "status": status, "cwd": "/x", "where": "私人名稱"}


def test_沒有_Herdr_就是空的(tmp_path):
    assert herdr.load(tmp_path) == EMPTY


def test_對應對話與職業(tmp_path):
    _hc(tmp_path, {"terminals": [_term("t1"), _term("t2"), _term("t3", agent="zsh")]})
    d = _traveler(tmp_path)
    _put(d / "sessions/t1.json", {"sessionId": "aaa-1", "sessionName": "不要帶出來"})
    _put(d / "sessions/t2.json", {"sessionId": None})
    _put(d / "sessions/t9.json", {"sessionId": "ghost"})  # hc 沒列出＝已經關掉
    _put(d / "roster.json", {"version": 1, "updatedAt": 1, "agents": [
        {"address": "t1", "job": "thief"}, {"address": "t2", "job": "dragon"}, {"address": "imac/t1t", "job": "scholar"}]})
    out = herdr.load(tmp_path)
    assert out["addresses"] == {"aaa-1": "t1"}
    assert out["jobs"]["t1"] == "thief" and "t2" not in out["jobs"]
    assert "不要帶出來" not in json.dumps(out, ensure_ascii=False) and "私人名稱" not in json.dumps(out, ensure_ascii=False)
    assert (tmp_path / "hc.args").read_text().split() == ["ls", "--json"], "只准讀清單，且一輪只叫一次"


def test_同一個對話出現在兩個終端機時用較新的那個(tmp_path):
    _hc(tmp_path, {"terminals": [_term("t1"), _term("t2")]})
    for a, at in (("t1", 200), ("t2", 100)):
        _put(_traveler(tmp_path) / f"sessions/{a}.json", {"sessionId": "same", "updatedAt": at})
    assert herdr.load(tmp_path)["addresses"] == {"same": "t1"}


@pytest.mark.parametrize("body,code", [("不是 JSON", 0), ("[]", 0), ('{"terminals": 3}', 0), ('{"terminals": [null, {"address": 5}]}', 0), ("{}", 1)])
def test_hc_壞掉不影響其他(tmp_path, body, code):
    _hc(tmp_path, body, code)
    assert herdr.load(tmp_path)["addresses"] == {}


def test_hc_卡住會放棄(tmp_path, monkeypatch):
    _hc(tmp_path, "{}")

    def hang(*a, **k):
        assert 0 < k["timeout"] <= 3
        raise subprocess.TimeoutExpired(a[0], k["timeout"])
    monkeypatch.setattr(herdr.subprocess, "run", hang)
    assert herdr.load(tmp_path) == EMPTY


@pytest.mark.parametrize("address", ["../secret", "../../../../secret", "a/../../secret", "/etc/x", "", "t1\n", "x" * 200])
def test_奇怪的位址不拿來組路徑(tmp_path, address):
    _hc(tmp_path, {"terminals": [_term(address)]})
    d = _traveler(tmp_path)
    (d / "sessions/a").mkdir(parents=True)
    for decoy in (tmp_path / ".config/secret.json", d / "secret.json", d / "sessions/t1\n.json"):
        _put(decoy, {"sessionId": "leak"})
    assert herdr.load(tmp_path)["addresses"] == {}


@pytest.mark.parametrize("roster", ["壞掉", [], {"agents": 3}, {"version": 2, "agents": [{"address": "t1", "job": "thief"}]},
                                    {"version": 1, "agents": [None, {"address": 1, "job": "thief"}, {"address": "t1", "job": ["thief"]}]}])
def test_名冊壞掉或版本不認得就當沒有(tmp_path, roster):
    _put(_traveler(tmp_path) / "roster.json", roster)
    assert herdr.load(tmp_path)["jobs"] == {}


def test_Claude_自己寫的狀態只認得這幾種而且不碰鑰匙檔(tmp_path, monkeypatch):
    d = tmp_path / ".claude/sessions"
    me = os.getpid()
    _put(d / f"{me}.json", {"sessionId": "live", "status": "busy", "statusUpdatedAt": 1, "peer": "x"})
    _put(d / f"{me}.key", "絕對不能開")
    _put(d / "999999.json", {"sessionId": "dead", "status": "busy"})  # 程式已經不在了
    _put(d / "abc.json", {"sessionId": "odd", "status": "busy"})
    opened = []
    real = type(d).open
    monkeypatch.setattr(type(d), "open", lambda self, *a, **k: (opened.append(self.name), real(self, *a, **k))[1])
    assert herdr.load(tmp_path)["status"] == {"live": "working"}
    assert not any(n.endswith(".key") for n in opened)
    for raw, want in (("idle", {"live": "rest"}), ("shell", {"live": "working"}), ("waiting", {"live": "blocked"}), ("sleeping", {}), (None, {}), (["busy"], {})):
        _put(d / f"{me}.json", {"sessionId": "live", "status": raw})
        assert herdr.load(tmp_path)["status"] == want, raw



def test_正在跑的對話清單_讀不準就說不知道(tmp_path):
    d = tmp_path / ".claude/sessions"
    running = lambda: herdr.load(tmp_path)["running"]
    assert running() is None, "沒有這個資料夾（舊版 Claude Code）"
    _put(d / "999999.json", {"sessionId": "dead", "status": "busy"})
    assert running() == [], "全部關掉＝確定沒人在跑，不是不知道"
    me = d / f"{os.getpid()}.json"
    _put(me, {"sessionId": "live", "status": "新的狀態"})
    assert running() == ["live"], "狀態不認得也算在跑"
    _put(me, '{"sessionId": "li')
    assert running() is None, "程式活著但檔案寫到一半"


# --- 隊伍 ------------------------------------------------------------------

def _row(i, minutes=1):
    return {"id": f"s{i}", "session_id": f"sid{i}", "project": f"p{i}", "percent": 40.0,
            "last_active_at": (NOW - timedelta(minutes=minutes)).isoformat()}


def _links(**k):
    return {**EMPTY, **k}


def test_隊員帶位址與狀態_對話編號不外流():
    members, _, mem = party.build([_row(1), _row(2)], None, NOW, {}, _links(addresses={"sid1": "t1"}, status={"sid2": "rest"}))
    by = {m["id"]: m for m in members}
    assert (by["s1"]["address"], by["s1"]["status"]) == ("t1", None)
    assert (by["s2"]["address"], by["s2"]["status"]) == (None, "rest")
    assert "sid1" not in json.dumps([members, mem])



def test_關掉的對話馬上算休息_不用最近活動去猜():
    def status(running, **row):
        [m] = party.build([{**_row(1), **row}], None, NOW, {}, _links(running=running))[0]
        return m["status"]
    assert status(["別人"]) == "rest" and status([]) == "rest"
    assert status(["sid1"]) is None, "還在跑但狀態不認得：照舊看最近活動"
    assert status(None) is None, "清單讀不到：照舊看最近活動"
    assert status([], session_id=None) is None, "Dispatch 不在清單裡，不能當成關掉"


def test_名冊的職業優先而且可以重複():
    links = _links(addresses={"sid1": "t1", "sid2": "t2"}, jobs={"t1": "dancer", "t2": "dancer"})
    members, _, _ = party.build([_row(1), _row(2), _row(3)], None, NOW, {}, links)
    jobs = {m["id"]: m["job"] for m in members}
    assert jobs["s1"] == jobs["s2"] == "dancer" and jobs["s3"] in JOBS


def test_名冊來了不會害別人換職業_新人盡量不撞():
    before, _, mem = party.build([_row(1), _row(2)], None, NOW, {})
    own = {m["id"]: m["job"] for m in before}
    links = _links(addresses={"sid3": "t3"}, jobs={"t3": own["s1"]})
    after, _, mem = party.build([_row(1), _row(2), _row(3), _row(4)], None, NOW, mem, links)
    jobs = {m["id"]: m["job"] for m in after}
    assert {k: jobs[k] for k in own} == own and jobs["s3"] == own["s1"]
    assert jobs["s4"] not in (jobs["s1"], jobs["s2"], jobs["s3"])


def test_Herdr_關掉後照常運作():
    links = _links(addresses={"sid1": "t1", "sid2": "t2"}, jobs={"t1": "thief", "t2": "thief"})
    _, _, mem = party.build([_row(1), _row(2)], None, NOW, {}, links)
    members, _, _ = party.build([_row(1), _row(2)], None, NOW, json.loads(json.dumps(mem)))
    assert [m["address"] for m in members] == [None, None]
    assert len({m["job"] for m in members}) == 2, "沒有名冊時用自己的分配，照舊不重複"


def test_借來的職業在_Herdr_關掉後不會擠掉別人():
    before, _, mem = party.build([_row(1), _row(2)], None, NOW, {})
    own = {m["id"]: m["job"] for m in before}
    links = _links(addresses={"sid1": "t1"}, jobs={"t1": own["s2"]})
    _, _, mem = party.build([_row(1), _row(2)], None, NOW, mem, links)
    after, _, _ = party.build([_row(1), _row(2)], None, NOW, json.loads(json.dumps(mem)))
    assert {m["id"]: m["job"] for m in after}["s2"] == own["s2"]


def test_八個人都有名冊職業也不會炸():
    links = _links(addresses={f"sid{i}": f"t{i}" for i in range(7)}, jobs={f"t{i}": JOBS[i] for i in range(7)})
    members, _, _ = party.build([_row(i) for i in range(8)], None, NOW, {}, links)
    assert len(members) == 8 and all(m["job"] in JOBS for m in members)


def test_main_有接上而且讀取失敗也照樣出隊伍(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    state_dir = tmp_path / "cache"
    monkeypatch.setattr(main, "STATE_DIR", state_dir)
    monkeypatch.setattr(main, "STATE_FILE", state_dir / "state.json")
    monkeypatch.setattr(main, "DISPATCH_DIR", tmp_path / "none")
    monkeypatch.setattr(main, "fetch_usage_throttled", lambda: (None, "測試"))
    f = tmp_path / ".claude/projects/-Users-u-Claude-demo/sid-1.jsonl"
    _put(f, json.dumps({"type": "assistant", "message": {"model": "claude-opus-5-6", "usage": {"input_tokens": 100}}}) + "\n")
    _hc(tmp_path, {"terminals": [_term("t1")]})
    _put(_traveler(tmp_path) / "sessions/t1.json", {"sessionId": "sid-1"})
    _put(_traveler(tmp_path) / "roster.json", {"version": 1, "agents": [{"address": "t1", "job": "cleric"}]})
    read = lambda: json.loads((state_dir / "state.json").read_text(encoding="utf-8"))
    assert main.main() == 0
    text = (state_dir / "state.json").read_text(encoding="utf-8")
    assert (read()["party"][0]["address"], read()["party"][0]["job"]) == ("t1", "cleric")
    assert "sid-1" not in text and "私人名稱" not in text
    monkeypatch.setattr(herdr, "load", lambda *a: 1 / 0)
    assert main.main() == 0
    assert len(read()["party"]) == 1 and not any("隊伍" in e or "Herdr" in e for e in read()["errors"])
