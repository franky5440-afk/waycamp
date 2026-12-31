"""A 包補充：契約沒蓋到的瘦身與升版路徑。"""
import json
from datetime import datetime, timedelta, timezone

from collector import history, main, pricing, transcript_scan

TW = timezone(timedelta(hours=8))
M = "claude-opus-5-5"


def _line(mid, ts, out=10):
    return json.dumps({"type": "assistant", "timestamp": ts, "message": {
        "id": mid, "model": M, "usage": {"input_tokens": 1, "output_tokens": out}}}) + "\n"


def _project(tmp_path):
    proj = tmp_path / "projects" / "-Users-u-Claude-demo"
    proj.mkdir(parents=True)
    return proj


def _ledger(cache, day, out, version=3):
    cache.mkdir(exist_ok=True)
    raw = json.dumps({"schema_version": version, "days": {
        day: {"by_model": {M: {"output_tokens": out}}, "projects": {"舊": out}}}})
    (cache / history.HISTORY_FILE).write_text(raw, encoding="utf-8")
    return raw


def test_壞時間與已刪除的檔案明細都清掉(tmp_path):
    proj = _project(tmp_path)
    now = datetime.now(TW)
    f = proj / "a.jsonl"
    f.write_text(_line("bad", "壞掉") + _line("none", None) + _line("ok", now.isoformat()), encoding="utf-8")
    kw = dict(cache_dir=tmp_path / "c", projects_dir=tmp_path / "projects")
    path = tmp_path / "c" / transcript_scan.CACHE_FILE
    transcript_scan.scan(**kw)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data["files"][str(f)]["messages"]) == {"ok"}
    data["files"]["gone"] = {"version": transcript_scan.FILE_CACHE_VERSION, "size": 1, "mtime": 1, "offset": 1,
                             "messages": {"old": {"model": M, "usage": {}, "timestamp": "2026-01-01T00:00:00Z"}},
                             "anonymous": []}
    path.write_text(json.dumps(data), encoding="utf-8")
    transcript_scan.scan(**kw)
    gone = json.loads(path.read_text(encoding="utf-8"))["files"]["gone"]
    assert gone["messages"] == {} and gone["offset"] == 1


def test_價格表一輪只讀一次(tmp_path, monkeypatch):
    proj = _project(tmp_path)
    now = datetime.now(TW).isoformat()
    for name in ("a", "b"):
        (proj / f"{name}.jsonl").write_text(_line(name + "1", now) + _line(name + "2", now), encoding="utf-8")
    table = pricing.load_table()
    calls = []
    monkeypatch.setattr(pricing, "load_table", lambda *a: calls.append(1) or table)
    transcript_scan.scan(cache_dir=tmp_path / "c", projects_dir=tmp_path / "projects")
    assert len(calls) == 1
    del calls[:]
    history.rebuild(tmp_path / "h", tmp_path / "projects")
    assert len(calls) == 1


def test_跨日歸檔先跑也照樣升版重建(tmp_path):
    """main 的順序是先 scan（跨日會 record_day）再同步帳本。"""
    cache = tmp_path / "c"
    ts = datetime.now(TW) - timedelta(days=3)
    day = ts.date().isoformat()
    raw = _ledger(cache, day, 1000)
    yesterday = (datetime.now(TW) - timedelta(days=1)).date().isoformat()
    (cache / transcript_scan.TOTALS_CACHE).write_text(json.dumps(
        {"scan_date": yesterday, "today_by_model": {M: {"output_tokens": 5}}}), encoding="utf-8")
    (_project(tmp_path) / "a.jsonl").write_text(_line("a", ts.isoformat()), encoding="utf-8")

    transcript_scan.scan(cache_dir=cache, projects_dir=tmp_path / "projects")
    assert history.load(cache)["schema_version"] == 3
    assert main._sync_history(cache, tmp_path / "projects") == []

    store = history.load(cache)
    assert store["schema_version"] == 4
    assert store["days"][day]["projects"] == {"舊": 1000}
    assert store["days"][yesterday]["by_model"][M]["output_tokens"] == 5
    backup = json.loads((cache / history.V3_BACKUP_FILE).read_text(encoding="utf-8"))
    assert backup["days"][day] == json.loads(raw)["days"][day]


def test_既有備份不覆蓋且同量時用重算的那份(tmp_path):
    cache = tmp_path / "c"
    ts = datetime.now(TW) - timedelta(days=2)
    day = ts.date().isoformat()
    _ledger(cache, day, 11)
    (cache / history.V3_BACKUP_FILE).write_text("先前的備份", encoding="utf-8")
    (_project(tmp_path) / "a.jsonl").write_text(_line("a", ts.isoformat()), encoding="utf-8")
    history.rebuild(cache, tmp_path / "projects")
    assert (cache / history.V3_BACKUP_FILE).read_text(encoding="utf-8") == "先前的備份"
    assert history.load(cache)["days"][day]["projects"] == {"demo": 11}
