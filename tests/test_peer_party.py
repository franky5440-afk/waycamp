"""另一台電腦的對話也要跟 Herdr 同職業、同動作；HP 以自動壓縮點為滿分。

介面：
  peer.fetch_peer(...)["party"]：對方自己的隊員（host 為 null 的），欄位 id／project／hp／last_active_at／address／status；舊版對方沒有就是 []
  herdr.load()["remotes"]：hc 列出的遠端 Claude 位址（「機器名/位址」）
  session_context.compact_window(model, context_window, settings) -> 自動壓縮點
"""
import json
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from collector import herdr, party, peer, session_context
from tests.test_herdr_link import _hc, _put, _term, _traveler

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone(timedelta(hours=8)))
AT = (NOW - timedelta(minutes=1)).isoformat()


def _member(**k):
    return {"id": "abc123", "project": "demo", "job": "hunter", "hp": 42, "state": "active", "last_active_at": AT,
            "host": None, "address": "t1t", "status": "blocked", **k}


def _session(project="demo"):
    return {"project": project, "tokens": 200000, "context_window": 1000000, "percent": 20.0,
            "model": "claude-opus-5-6", "last_active_at": AT}


def _fetch(members, sessions=()):
    state = {"generated_at": NOW.isoformat(), "sessions": list(sessions)}
    if members is not None:
        state["party"] = members
    return peer.fetch_peer({"ssh_target": "x", "label": "M3"}, now=NOW,
                           runner=lambda *a, **k: SimpleNamespace(returncode=0, stdout=json.dumps(state)))


def _links(**k):
    return {"addresses": {}, "jobs": {}, "status": {}, "remotes": [], **k}


def _build(peer_state, links=None):
    return party.build([], peer_state, NOW, {}, links)[0]


def test_對方的隊員跟_Herdr_同職業同動作():
    links = _links(remotes=["imac/t1t"], jobs={"imac/t1t": "scholar"})
    [m] = _build(_fetch([_member()], [_session()]), links)
    assert (m["project"], m["job"], m["address"], m["status"], m["hp"], m["host"]) == ("demo", "scholar", "imac/t1t", "blocked", 42, "M3")


def test_這台沒有_Herdr_時照樣知道對方在等人():
    [m] = _build(_fetch([_member()]))
    assert (m["address"], m["status"]) == (None, "blocked")


def test_兩台遠端有同樣的位址就不硬對():
    links = _links(remotes=["imac/t1t", "linux/t1t"], jobs={"imac/t1t": "scholar", "linux/t1t": "thief"})
    assert _build(_fetch([_member()]), links)[0]["address"] is None


def test_只收對方自己的人_不轉手第三台也不收回自己():
    out = _fetch([_member(), _member(id="mine", host="M6"), _member(id="x2", host=3)])
    assert [m["id"] for m in out["party"]] == ["abc123"]


def test_對方是舊版時退回_sessions():
    out = _fetch(None, [_session("old")])
    assert out["party"] == [] and out["ok"]
    [m] = _build(out)
    assert (m["project"], m["address"], m["status"]) == ("old", None, None)
    assert m["hp"] == 50, "20 萬對 40 萬的壓縮點"


@pytest.mark.parametrize("bad", [
    {"address": "../../x"}, {"address": "imac/t1"}, {"address": 5}, {"status": "dance"}, {"status": ["blocked"]}])
def test_對方的位址與狀態不合格就當沒有(bad):
    [m] = _fetch([_member(**bad)])["party"]
    assert m[next(iter(bad))] is None


@pytest.mark.parametrize("bad", [
    None, 3, _member(id=None), _member(id=""), _member(project=None), _member(last_active_at=5),
    _member(hp="9"), _member(hp=True), _member(hp=101), _member(hp=-1)])
def test_壞掉的隊員丟掉_其他人照收(bad):
    out = _fetch([bad, _member(id="good", secret="不要帶過來", project="長" * 500)])
    assert [m["id"] for m in out["party"]] == ["good"]
    assert "不要帶過來" not in json.dumps(out, ensure_ascii=False) and len(out["party"][0]["project"]) == 200


def test_人數有上限_party_不是清單也不會炸():
    assert len(_fetch([_member(id=f"m{i}") for i in range(50)])["party"]) == party.MAX_MEMBERS
    assert _fetch({"a": 1})["party"] == []


def test_遠端位址列出來(tmp_path):
    _hc(tmp_path, {"terminals": [_term("t1"), _term("imac/t1t"), _term("imac/t2", agent="zsh"), _term("a/../b")]})
    assert herdr.load(tmp_path)["remotes"] == ["imac/t1t"]


def _named(home, names, caches):
    """names：正在跑的對話名稱；caches：終端機 -> 快取內容。"""
    _hc(home, {"terminals": [_term(a) for a in caches]})
    for address, data in caches.items():
        _put(_traveler(home) / f"sessions/{address}.json", data)
    for (pid, (sid, name)) in zip((os.getpid(), os.getppid()), names):
        _put(home / f".claude/sessions/{pid}.json", {"sessionId": sid, "name": name, "status": "waiting"})
    return herdr.load(home)["addresses"]


def test_快取沒有對話編號時用唯一的名稱對(tmp_path):
    assert _named(tmp_path, [("s1", "demo"), ("s2", "other")], {"t1t": {"sessionName": "demo"}}) == {"s1": "t1t"}


@pytest.mark.parametrize("names,caches", [
    ([("s1", "demo"), ("s2", "demo")], {"t1": {"sessionName": "demo"}}),
    ([("s1", "demo")], {"t1": {"sessionName": "demo"}, "t2": {"sessionName": "demo"}}),
    ([("s1", None)], {"t1": {"sessionName": None}}),
    ([("s1", "")], {"t1": {"sessionName": ""}}),
])
def test_名稱不唯一或沒有名稱就不對(tmp_path, names, caches):
    assert _named(tmp_path, names, caches) == {}


def test_已經用編號對到的不會被名稱搶走(tmp_path):
    got = _named(tmp_path, [("s1", "demo")], {"t1": {"sessionId": "s1", "sessionName": "x"}, "t2": {"sessionName": "demo"}})
    assert got == {"s1": "t1"}


M = 1_000_000


@pytest.mark.parametrize("model,window,settings,want", [
    ("claude-opus-5-6", M, {}, 400_000),
    ("claude-fable-5-2", M, {}, 400_000),
    ("claude-haiku-5-5", M, {}, 400_000),
    ("claude-opus-4-8[1m]", M, {}, 400_000),
    ("claude-opus-4-6[1m]", M, {}, M),
    ("claude-3-old", 200_000, {}, 200_000),
    ("claude-opus-5-6", M, {"autoCompactWindow": 600_000}, 600_000),
    ("claude-opus-5-6", M, {"autoCompactWindow": 600_000, "modelSettings": {"claude-opus-5-6": {"autoCompactWindow": 250_000}}}, 250_000),
    ("claude-opus-5-6[1m]", M, {"modelSettings": {"claude-opus-5-6": {"autoCompactWindow": 250_000}}}, 250_000),
    ("claude-opus-5-6", M, {"autoCompactWindow": 600_000, "modelSettings": {"claude-opus-5-6": {"autoCompactWindow": "auto"}}}, 400_000),
    ("claude-opus-5-6", M, {"modelSettings": {"claude-opus-5-5": {"autoCompactWindow": 250_000}}}, 400_000),
    ("claude-opus-5-6", M, {"autoCompactWindow": 9 * M}, M),
    ("claude-opus-5-6", M, {"autoCompactWindow": 5}, 400_000),
    ("claude-opus-5-6", M, {"autoCompactWindow": True, "modelSettings": 3}, 400_000),
    ("claude-opus-5-6", M, None, 400_000),
    (None, None, {}, None),
])
def test_自動壓縮點(model, window, settings, want):
    assert session_context.compact_window(model, window, settings) == want


def test_本機的_HP_以壓縮點為滿分_而且照設定(tmp_path):
    f = tmp_path / "p/-Users-u-demo/s.jsonl"
    _put(f, json.dumps({"type": "attachment", "attachment": {"type": "model", "identity": {"modelId": "claude-opus-5-6"}}}) + "\n"
         + json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": 100_000}}}) + "\n")
    def hp(settings):
        rows = party.collect(tmp_path / "p", settings=settings)
        return party.build(rows, None, datetime.now(timezone.utc), {})[0][0]["hp"]
    assert hp({}) == 75 and hp({"autoCompactWindow": 200_000}) == 50


@pytest.mark.parametrize("members,sessions", [
    ([_member(project="\ud800")], []), ([_member(id="\ud800")], []), ([], [_session("\ud800")])])
def test_對方送來無法存檔的字元時只丟掉對方那段(members, sessions):
    out = _fetch(members, sessions)
    assert not out["ok"] and out["party"] == out["sessions"] == []
    json.dumps(out, ensure_ascii=False).encode("utf-8")
