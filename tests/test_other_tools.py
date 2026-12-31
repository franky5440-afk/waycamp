"""其他工具的額度（SPEC §15）：Codex 讀本機紀錄，Antigravity 問它自己的指令。"""
import importlib
import json
import os
import re
import stat
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from collector import main

TW = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 31, 16, 0, tzinfo=TW)
SECRET = "這句是對話內容不得外流"
KEYS = {"id", "label", "percent", "severity", "window_minutes", "resets_at", "seen_at", "elapsed_percent", "forecast"}
UNKNOWN = {"status": "unknown", "percent_at_reset": None, "early_minutes": None}


@pytest.fixture
def tools(monkeypatch, tmp_path):
    mod = importlib.import_module("collector.other_tools")
    monkeypatch.setattr(mod, "AGY_PATHS", [tmp_path / "bin" / "agy"])  # 不碰真的 agy
    return mod


@pytest.fixture
def box(tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "cache").mkdir()
    return tmp_path


def collect(mod, box, now=NOW):
    return mod.collect(home=box / "home", cache_dir=box / "cache", now=now)


def window(used, minutes=43200, left=timedelta(hours=20)):
    return {"used_percent": used, "window_minutes": minutes, "resets_at": int((NOW + left).timestamp())}


def event(primary, secondary=None, at=NOW - timedelta(hours=18)):
    stamp = at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    limits = {"limit_id": "codex", "primary": primary, "secondary": secondary, "plan_type": "free"}
    return {"timestamp": stamp, "type": "event_msg", "payload": {"type": "token_count", "info": None, "rate_limits": limits}}


def codex_file(box, name, rows, age=0, day="2026/12/30"):
    path = box / "home" / ".codex" / "sessions" / day / f"{name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join((r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)) + "\n" for r in rows))
    os.utime(path, (NOW.timestamp() - age,) * 2)
    return path


def agy_answer(*remaining, reset="2027-01-01T01:54:53Z"):
    groups = [{"name": f"g{i}", "buckets": [{"id": f"b{i}", "window": "weekly", "remaining_fraction": r, "reset_time": reset}]}
              for i, r in enumerate(remaining)]
    return json.dumps({"status": "SUCCESS", "response": SECRET, "command": {"name": "usage", "data": {"groups": groups}}})


def fake_agy(box, body):
    """假的 agy：每次被叫就記下參數與所在資料夾。"""
    path = box / "bin" / "agy"
    path.parent.mkdir(exist_ok=True)
    path.write_text(f'#!/bin/sh\necho "$PWD|$*" >> "{box}/calls"\n{body}\n')
    path.chmod(0o755)


def says(box, text):
    (box / "answer").write_text(text)
    fake_agy(box, f'cat "{box}/answer"')


def calls(box):
    f = box / "calls"
    return f.read_text().splitlines() if f.exists() else []


# --- 沒裝就沒事 -------------------------------------------------------------

def test_兩個都沒裝就是空的而且不報錯(tools, box):
    assert collect(tools, box) == ([], [])


# --- Codex ------------------------------------------------------------------

def test_codex_一列的完整內容(tools, box):
    codex_file(box, "a", [{"type": "x", "payload": {"text": SECRET}}, event(window(95.0))])
    rows, errors = collect(tools, box)
    assert errors == [] and len(rows) == 1
    row = rows[0]
    assert set(row) == KEYS
    assert (row["id"], row["label"], row["percent"], row["severity"], row["window_minutes"]) == ("codex", "Codex", 95, "normal", 43200)
    assert row["resets_at"] == "2027-01-01T12:00:00+08:00"
    assert row["seen_at"] == "2026-12-30T22:00:00+08:00"
    assert row["elapsed_percent"] == pytest.approx(97.2, abs=.1)
    assert row["forecast"] == UNKNOWN, "18 小時前的數字不拿來預估"


def test_codex_剛更新的數字才預估(tools, box):
    codex_file(box, "a", [event(window(40, 300, timedelta(minutes=150)), at=NOW - timedelta(minutes=5))])
    row = collect(tools, box)[0][0]
    assert row["elapsed_percent"] == pytest.approx(50)
    assert row["forecast"] == {"status": "ok", "percent_at_reset": 80, "early_minutes": None}


@pytest.mark.parametrize("seconds,status", [(900, "ok"), (901, "unknown")])
def test_超過十五分鐘就不預估(tools, box, seconds, status):
    codex_file(box, "a", [event(window(40, 300, timedelta(minutes=150)), at=NOW - timedelta(seconds=seconds))])
    assert collect(tools, box)[0][0]["forecast"]["status"] == status


def test_codex_取檔案裡最後一筆有效的(tools, box):
    codex_file(box, "a", [event(window(10)), event(window(20)), event(None), "{壞掉的一行", '"token_count"', event("亂寫")])
    assert collect(tools, box)[0][0]["percent"] == 20


def test_codex_取最近更新的檔_沒有額度的檔往前找(tools, box):
    codex_file(box, "舊", [event(window(11))], age=500, day="2026/12/01")
    codex_file(box, "中", [event(window(22))], age=300, day="2026/11/01")
    for i in range(8):
        codex_file(box, f"新{i}", [event(None)], age=i)
    assert collect(tools, box)[0][0]["percent"] == 22


def test_codex_有兩個窗口時顯示用得最兇的(tools, box):
    codex_file(box, "a", [event(window(30, 300, timedelta(hours=1)), window(70, 10080, timedelta(days=2)))])
    row = collect(tools, box)[0][0]
    assert (row["percent"], row["window_minutes"]) == (70, 10080)


def test_codex_已重置的窗口不參加比較(tools, box):
    codex_file(box, "a", [event(window(99, 300, timedelta(hours=-1)), window(70, 10080, timedelta(days=2)))])
    assert collect(tools, box)[0][0]["percent"] == 70


@pytest.mark.parametrize("left", [timedelta(0), timedelta(seconds=-1), timedelta(days=-9)])
def test_codex_過了重置時間的舊數字不得顯示(tools, box, left):
    codex_file(box, "a", [event(window(95, left=left))])
    (row,), errors = collect(tools, box)
    assert set(row) == KEYS and errors == []
    assert row["percent"] is None and row["elapsed_percent"] is None and row["forecast"] == UNKNOWN
    assert row["resets_at"] is None and row["seen_at"] == "2026-12-30T22:00:00+08:00"


@pytest.mark.parametrize("bad", [True, "95", None, -1, float("nan"), float("inf")])
def test_codex_百分比不是正常數字就不採用(tools, box, bad):
    codex_file(box, "a", [event(window(12)), event(window(bad))])
    rows, _ = collect(tools, box)
    assert rows[0]["percent"] == 12
    json.dumps(rows, allow_nan=False)


@pytest.mark.parametrize("change", [{"resets_at": None}, {"resets_at": "x"}, {"resets_at": 1e30}, {"window_minutes": None}, {"window_minutes": 0}])
def test_codex_時間欄位壞掉就不採用(tools, box, change):
    codex_file(box, "a", [event(window(12)), event({**window(50), **change})])
    assert collect(tools, box)[0][0]["percent"] == 12


def test_codex_只讀檔尾但夠長(tools, box):
    filler = json.dumps({"type": "x", "payload": {"text": "a" * 1000}})
    codex_file(box, "近", [event(window(33))] + [filler] * 600)
    assert collect(tools, box)[0][0]["percent"] == 33
    codex_file(box, "近", [event(window(33))] + [filler] * 5000)
    assert collect(tools, box)[0] == [], "離檔尾 5MB 遠的不找，免得每 30 秒讀整個檔"


# --- Antigravity --------------------------------------------------------------

def test_agy_一列的完整內容(tools, box):
    says(box, agy_answer(0.19133360683918))
    rows, errors = collect(tools, box)
    assert errors == [] and len(rows) == 1
    row = rows[0]
    assert set(row) == KEYS
    assert (row["id"], row["label"], row["percent"], row["severity"], row["window_minutes"]) == ("antigravity", "Antigravity", 80.9, "normal", 10080)
    assert row["resets_at"] == "2027-01-01T09:54:53+08:00" and row["seen_at"] == NOW.isoformat()
    assert row["elapsed_percent"] == pytest.approx(89.3, abs=.1)
    assert row["forecast"]["status"] == "ok" and row["forecast"]["percent_at_reset"] == pytest.approx(90.5, abs=.2)


def test_agy_只問額度_而且不在專案資料夾裡執行(tools, box):
    says(box, agy_answer(.5))
    collect(tools, box)
    where, args = calls(box)[0].split("|")
    assert args == "-p /usage --output-format json"
    assert Path(where).resolve() == (box / "cache").resolve()


def test_agy_多組額度取剩最少的(tools, box):
    says(box, agy_answer(.9, .25, .6))
    assert collect(tools, box)[0][0]["percent"] == 75


def test_agy_十分鐘才問一次(tools, box):
    says(box, agy_answer(.5))
    collect(tools, box)
    says(box, agy_answer(.4))
    row = collect(tools, box, NOW + timedelta(seconds=599))[0][0]
    assert len(calls(box)) == 1 and row["percent"] == 50 and row["seen_at"] == NOW.isoformat()
    assert collect(tools, box, NOW + timedelta(seconds=600))[0][0]["percent"] == 60
    assert len(calls(box)) == 2


def test_agy_沿用的數字過了重置時間就不顯示(tools, box):
    says(box, agy_answer(.5, reset=(NOW + timedelta(minutes=5)).isoformat()))
    collect(tools, box)
    row = collect(tools, box, NOW + timedelta(minutes=6))[0][0]
    assert row["percent"] is None and row["resets_at"] is None


BAD = ["exit 3", "echo 不是json", "echo '[]'", "echo '{}'", f"echo '{SECRET}' >&2; exit 1",
       """echo '{"command":{"data":{"groups":[{"buckets":[{"window":"weekly","remaining_fraction":"x","reset_time":"2027-01-01T01:54:53Z"}]}]}}}'"""]


@pytest.mark.parametrize("body", BAD)
def test_agy_失敗時沿用上次並說明_也不連續重試(tools, box, body):
    says(box, agy_answer(.5))
    collect(tools, box)
    fake_agy(box, body)
    for seconds in (600, 630, 1199):
        rows, errors = collect(tools, box, NOW + timedelta(seconds=seconds))
        assert rows[0]["percent"] == 50 and rows[0]["seen_at"] == NOW.isoformat()
        assert errors == ["Antigravity 額度查詢失敗，顯示的是上次取得的資料"]
    assert len(calls(box)) == 2, "失敗也要等十分鐘才再問"
    says(box, agy_answer(.3))
    rows, errors = collect(tools, box, NOW + timedelta(seconds=1200))
    assert rows[0]["percent"] == 70 and errors == []


@pytest.mark.parametrize("body", BAD)
def test_agy_從來沒成功過(tools, box, body):
    fake_agy(box, body)
    for _ in range(2):
        (row,), errors = collect(tools, box)
        assert set(row) == KEYS and row["percent"] is None and row["seen_at"] is None and row["resets_at"] is None
        assert errors == ["Antigravity 額度查詢失敗"]
    assert len(calls(box)) == 1


def test_agy_卡住時整組收掉_不拖住整支程式(tools, box, monkeypatch):
    monkeypatch.setattr(tools, "AGY_TIMEOUT", 1)
    # 子行程握著輸出不放：只殺外層的話會一直等下去，還會留下孤兒
    fake_agy(box, f'sleep 20 &\necho $! > "{box}/pid"\nsleep 20')
    start = time.monotonic()
    _, errors = collect(tools, box)
    assert time.monotonic() - start < 5 and errors
    time.sleep(.3)
    with pytest.raises(ProcessLookupError):
        os.kill(int((box / "pid").read_text()), 0)


DETACHED = 'python3 -c "import os,time; os.setsid(); time.sleep(6)" &\nsleep .5\n'


@pytest.mark.parametrize("then,percent", [("sleep 6", None), ('cat "{box}/answer"', 50)])
def test_agy_留下握著輸出的獨立行程也不卡住(tools, box, monkeypatch, then, percent):
    """自成 session 的孫行程殺不到，等它放開輸出就會一直握著 collector 的鎖。"""
    monkeypatch.setattr(tools, "AGY_TIMEOUT", 2)
    (box / "answer").write_text(agy_answer(.5))
    fake_agy(box, DETACHED + then.format(box=box))
    start = time.monotonic()
    rows, errors = collect(tools, box)
    assert time.monotonic() - start < 4 and rows[0]["percent"] == percent and bool(errors) == (percent is None)
    collect(tools, box)
    assert len(calls(box)) == 1


def test_快取寫不進去就不問_也不影響_codex(tools, box):
    codex_file(box, "a", [event(window(5))])
    says(box, agy_answer(.5))
    (box / "cache").chmod(0o500)
    try:
        rows, errors = collect(tools, box)
    finally:
        (box / "cache").chmod(0o700)
    assert calls(box) == [], "記不住問過了，就會變成每 30 秒問一次"
    assert rows[0]["id"] == "codex" and rows[0]["percent"] == 5 and len(errors) == 1


def test_問到一半被砍_下一輪不會馬上重問(tools, box, monkeypatch):
    says(box, agy_answer(.5))
    monkeypatch.setattr(tools, "_ask_agy", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        collect(tools, box)
    monkeypatch.undo()
    monkeypatch.setattr(tools, "AGY_PATHS", [box / "bin" / "agy"])
    collect(tools, box, NOW + timedelta(seconds=30))
    assert calls(box) == []


def test_agy_部分額度沒有數字時保留其他組(tools, box):
    data = json.loads(agy_answer(.5, .1))
    del data["command"]["data"]["groups"][1]["buckets"][0]["remaining_fraction"]
    says(box, json.dumps(data))
    rows, errors = collect(tools, box)
    assert rows[0]["percent"] == 50 and errors == []


@pytest.mark.parametrize("fraction", [".5", ".12", ".123456789"])
def test_agy_重置時間有小數秒也讀得懂(tools, box, fraction):
    says(box, agy_answer(.5, reset=f"2027-01-01T01:54:53{fraction}Z"))
    assert collect(tools, box)[0][0]["resets_at"].startswith("2027-01-01T09:54:53")


def test_不是_macOS_就不找_agy():
    """那裡擋不住 agy 開瀏覽器，desklet 也不顯示這些額度。"""
    code = "import sys; sys.platform='linux'; from collector import other_tools as o; print(o.AGY_PATHS)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(__file__).parent.parent)
    assert out.stdout.strip() == "[]", out.stderr


def test_codex_多個檔取額度時間最新的(tools, box):
    codex_file(box, "剛寫入但額度較舊", [event(window(10), at=NOW - timedelta(hours=3))], age=0)
    codex_file(box, "額度較新", [event(window(80), at=NOW - timedelta(minutes=1))], age=5)
    assert collect(tools, box)[0][0]["percent"] == 80


def test_codex_離譜的窗口長度不採用(tools, box):
    codex_file(box, "a", [event(window(12)), event(window(50, 1e15))])
    rows, errors = collect(tools, box)
    assert rows[0]["percent"] == 12 and errors == []


def test_codex_資料夾裡的管線檔不會卡住(tools, box):
    codex_file(box, "a", [event(window(12))], age=5)
    os.mkfifo(box / "home/.codex/sessions/2026/12/30/x.jsonl")
    code = ("import sys,pathlib,datetime as d; from collector import other_tools as o; o.AGY_PATHS=[]; b=pathlib.Path(sys.argv[1]);"
            "print(o.collect(home=b/'home',cache_dir=b/'cache',now=d.datetime.fromisoformat(sys.argv[2]))[0][0]['percent'])")
    out = subprocess.run([sys.executable, "-c", code, str(box), NOW.isoformat()], capture_output=True, text=True, timeout=3,
                         cwd=Path(__file__).parent.parent)
    assert out.stdout.strip() == "12", out.stderr


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS 的沙箱")
def test_agy_查額度時不准開瀏覽器(tools, box):
    """沒登入時 agy 會開瀏覽器要人登入；背景每 10 分鐘跳一次視窗不能接受。"""
    (box / "answer").write_text(agy_answer(.5))
    # 126＝系統不准執行；路徑不存在，就算沒擋住也不會真的開東西
    fake_agy(box, f'/usr/bin/open "{box}/none" 2>/dev/null\n[ $? -eq 126 ] && cat "{box}/answer"')
    rows, errors = collect(tools, box)
    assert errors == [] and rows[0]["percent"] == 50


@pytest.mark.parametrize("text", ["壞掉", "[]", "null", '{"antigravity": 3}'])
def test_快取壞掉就重問(tools, box, text):
    says(box, agy_answer(.5))
    collect(tools, box)
    files = list((box / "cache").iterdir())
    assert [f.name for f in files] == ["tools_cache.json"]
    files[0].write_text(text)
    assert collect(tools, box)[0][0]["percent"] == 50


def test_時鐘往回調也會再問(tools, box):
    says(box, agy_answer(.5))
    collect(tools, box)
    collect(tools, box, NOW - timedelta(days=1))
    assert len(calls(box)) == 2


# --- 共同規則 -----------------------------------------------------------------

def test_順序固定_一邊壞掉不影響另一邊(tools, box):
    codex_file(box, "a", [event(window(5))])
    fake_agy(box, "exit 1")
    rows, errors = collect(tools, box)
    assert [r["id"] for r in rows] == ["codex", "antigravity"] and rows[0]["percent"] == 5 and len(errors) == 1


def test_不洩漏對話內容_快取只有自己能讀(tools, box):
    codex_file(box, "a", [{"payload": {"text": SECRET}}, event(window(5))])
    says(box, agy_answer(.5))
    out = json.dumps(collect(tools, box), ensure_ascii=False)
    cache = box / "cache" / "tools_cache.json"
    assert SECRET not in out and SECRET not in cache.read_text() and "\\u9019" not in cache.read_text()
    assert stat.S_IMODE(cache.stat().st_mode) == 0o600


def test_不碰別家的憑證檔():
    src = (Path(__file__).parent.parent / "collector" / "other_tools.py").read_text(encoding="utf-8")
    assert not re.search(r"auth\.json|oauth_creds|\.gemini|opencode|urllib|https?://", src)


def test_state_有_tools_欄位_而且不影響_ok():
    row = {"id": "codex"}
    state = main.build_state({"limits": []}, None, {"totals": {"today_by_model": {}, "week_by_model": {}}, "projects": []}, None, tools=[row])
    assert state["tools"] == [row] and state["ok"] is True
    assert main.build_state(None, "x", None, "y")["tools"] == []


@pytest.mark.parametrize("broken", [False, True])
def test_main_有接上(tools, box, monkeypatch, broken):
    codex_file(box, "a", [event(window(5, left=timedelta(days=3650)))])
    fake_agy(box, "exit 1")
    monkeypatch.setattr(main.Path, "home", lambda: box / "home")
    monkeypatch.setattr(main, "STATE_DIR", box / "cache")
    monkeypatch.setattr(main, "STATE_FILE", box / "cache" / "state.json")
    monkeypatch.setattr(main, "DISPATCH_DIR", box / "none")
    monkeypatch.setattr(main, "fetch_usage_throttled", lambda: ({"limits": []}, None))
    if broken:
        monkeypatch.setattr(tools, "collect", lambda **k: 1 / 0)
    assert main.main() == 0
    state = json.loads((box / "cache" / "state.json").read_text())
    assert [t["id"] for t in state["tools"]] == ([] if broken else ["codex", "antigravity"])
    assert any("其他工具" in e for e in state["errors"]) == broken
    assert ("Antigravity 額度查詢失敗" in state["errors"]) != broken
