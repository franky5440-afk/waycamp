"""A 包：file_offsets.json 只留本週明細（原本留著全部歷史，3 個月長到 33.7MB），以及帳本升版不得讓數字變少。"""
import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from collector import history, transcript_scan

TW = timezone(timedelta(hours=8))
M = "claude-opus-5-5"


def _line(mid, ts, out=10):
    msg = {"model": M, "usage": {"input_tokens": 1, "output_tokens": out,
                                 "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}
    if mid:
        msg["id"] = mid
    return json.dumps({"type": "assistant", "timestamp": ts.astimezone(timezone.utc).isoformat(), "message": msg}) + "\n"


@pytest.fixture
def env(tmp_path):
    proj = tmp_path / "projects" / "-Users-u-Claude-demo"
    proj.mkdir(parents=True)
    now = datetime.now(TW)
    monday = datetime.combine(now.date() - timedelta(days=now.weekday()), datetime.min.time(), tzinfo=TW)
    scan = lambda: transcript_scan.scan(cache_dir=tmp_path / "c", projects_dir=tmp_path / "projects")
    cache = lambda: json.loads((tmp_path / "c" / transcript_scan.CACHE_FILE).read_text(encoding="utf-8"))
    return proj, now, monday, scan, cache


def test_快取只留本週(env):
    proj, now, monday, scan, cache = env
    old = monday - timedelta(seconds=1)
    f = proj / "a.jsonl"
    f.write_text("".join(_line(f"old{i}", old) for i in range(500)) + _line(None, old)
                 + _line("edge", monday, 20) + _line("now", now, 30), encoding="utf-8")
    first = scan()
    entry = cache()["files"][str(f)]
    assert set(entry["messages"]) == {"edge", "now"}, "週一 00:00 整算本週，前一秒不算"
    assert entry["anonymous"] == []
    assert entry["offset"] == f.stat().st_size
    second = scan()
    assert second["bytes_read"] == 0, "瘦身不得造成重讀"
    assert second["totals"] == first["totals"]
    assert first["totals"]["week_by_model"][M]["output_tokens"] == 50


def test_既有的胖快取會自己瘦下來而且不必重讀(env):
    proj, now, monday, scan, cache = env
    f = proj / "a.jsonl"
    f.write_text(_line("now", now, 30), encoding="utf-8")
    before = scan()
    path = proj.parent.parent / "c" / transcript_scan.CACHE_FILE
    data = cache()
    data["files"][str(f)]["messages"]["old"] = {
        "model": M, "usage": {"output_tokens": 9}, "timestamp": (monday - timedelta(days=9)).isoformat()}
    path.write_text(json.dumps(data), encoding="utf-8")
    after = scan()
    assert after["bytes_read"] == 0 and after["totals"] == before["totals"]
    assert set(cache()["files"][str(f)]["messages"]) == {"now"}


def test_舊檔續寫後新舊各歸各的(env):
    proj, now, monday, scan, cache = env
    f = proj / "a.jsonl"
    f.write_text(_line("old", monday - timedelta(days=3), 1000), encoding="utf-8")
    assert scan()["totals"]["week_by_model"] == {}
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(_line("new", now, 5))
    os.utime(f, (now.timestamp() + 5, now.timestamp() + 5))
    assert scan()["totals"]["week_by_model"][M]["output_tokens"] == 5


def test_同一則回覆跨週一仍只算一次(env):
    proj, now, monday, scan, cache = env
    f = proj / "a.jsonl"
    f.write_text(_line("x", monday - timedelta(seconds=2), 1), encoding="utf-8")
    scan()
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(_line("x", monday + timedelta(seconds=2), 40))
    assert scan()["totals"]["week_by_model"][M]["output_tokens"] == 40


# --- 帳本升版 --------------------------------------------------------------

def _usage(out):
    return {"input_tokens": 0, "output_tokens": out, "cache_creation_input_tokens": 0,
            "cache_creation_1h_input_tokens": 0, "cache_read_input_tokens": 0}


def test_帳本升到第四版():
    assert history.SCHEMA_VERSION == 4


@pytest.mark.parametrize("ledger,transcript,kept", [(1000, 10, 1000), (10, 1000, 1000)])
def test_從第三版升上來時同一天取較大的那份(tmp_path, ledger, transcript, kept):
    """逐字稿可能已刪掉一部分；重建不得把當天數字改小。"""
    cache = tmp_path / "c"
    cache.mkdir()
    ts = datetime.now(TW) - timedelta(days=2)
    day = ts.date().isoformat()
    (cache / history.HISTORY_FILE).write_text(json.dumps({"schema_version": 3, "days": {
        day: {"by_model": {M: _usage(ledger)}, "projects": {"舊": ledger}},
        "2026-01-02": {"by_model": {M: _usage(77)}, "projects": {"更舊": 77}}}}), encoding="utf-8")
    proj = tmp_path / "projects" / "-Users-u-Claude-demo"
    proj.mkdir(parents=True)
    (proj / "a.jsonl").write_text(_line("a", ts, transcript), encoding="utf-8")
    history.rebuild(cache, tmp_path / "projects")
    store = history.load(cache)
    assert store["schema_version"] == 4
    assert store["days"][day]["by_model"][M]["output_tokens"] == kept
    assert set(store["days"][day]["projects"]) == ({"舊"} if ledger > transcript else {"demo"}), "模型與專案要來自同一份"
    assert store["days"]["2026-01-02"]["by_model"][M]["output_tokens"] == 77


def test_升版前先備份原帳本(tmp_path):
    cache = tmp_path / "c"
    cache.mkdir()
    raw = json.dumps({"schema_version": 3, "days": {"2026-01-02": {"by_model": {M: _usage(77)}, "projects": {}}}})
    (cache / history.HISTORY_FILE).write_text(raw, encoding="utf-8")
    history.rebuild(cache, tmp_path / "none")
    backup = cache / "history.v3.json"
    assert backup.read_text(encoding="utf-8") == raw
    assert backup.stat().st_mode & 0o777 == 0o600


def test_重建用的專案名與掃描同一套(tmp_path):
    """目錄名反解有損時要讀 cwd（SPEC §12.1），否則報表會出現 ------ 這種名字。"""
    proj = tmp_path / "projects" / "-Users-u-Claude-------"
    proj.mkdir(parents=True)
    ts = datetime.now(TW)
    (proj / "a.jsonl").write_text(json.dumps({"type": "user", "cwd": "/Users/u/Claude/業務自動助理"}) + "\n"
                                  + _line("a", ts), encoding="utf-8")
    history.rebuild(tmp_path / "c", tmp_path / "projects")
    (day,) = history.load(tmp_path / "c")["days"].values()
    assert set(day["projects"]) == {transcript_scan.project_name(proj)}
