"""A 包：Haiku 5.5 單次輸入超過 100,000 token 時每一格都是 5 倍價（官方模型頁，2026-12-31 查）。"""
import json
from datetime import datetime, timezone

import pytest

from collector import history, pricing, transcript_scan

H, L = "claude-haiku-5-5", "claude-haiku-5-5#long"


def _u(inp=0, out=0, w5=0, w1=0, read=0):
    return {"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": w5,
            "cache_creation_1h_input_tokens": w1, "cache_read_input_tokens": read}


def _line(mid, model, inp, out=7, read=0, create=0, ts=None):
    return json.dumps({"type": "assistant", "timestamp": (ts or datetime.now(timezone.utc)).isoformat(),
                       "message": {"id": mid, "model": model, "usage": {
                           "input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": read,
                           "cache_creation_input_tokens": create}}}) + "\n"


@pytest.mark.parametrize("usage,expected", [
    (_u(inp=100_000), H),                              # 剛好等於門檻算低價
    (_u(inp=100_001), L),
    (_u(inp=100_000, out=50_000), H),                  # 輸出不算進門檻
    (_u(inp=1, w5=40_000, w1=30_000, read=30_000), L),  # 四種輸入合計 100,001
    (_u(inp=0, w5=40_000, w1=30_000, read=30_000), H),
])
def test_依單次輸入量決定價目(usage, expected):
    assert pricing.usage_key(H, usage, pricing.load_table()) == expected


def test_沒有長輸入價的模型不受影響():
    t = pricing.load_table()
    assert pricing.usage_key("claude-opus-5-6", _u(inp=900_000), t) == "claude-opus-5-6"
    assert pricing.usage_key("沒見過的模型", _u(inp=900_000), t) == "沒見過的模型"


def test_門檻來自價格表而不是寫死():
    t = {"models": {"m": {"long_over": 10}, "m#long": {}}}
    assert pricing.usage_key("m", _u(inp=11), t) == "m#long"
    assert pricing.usage_key("m", _u(inp=10), t) == "m"


def test_掃描與歷史重建都逐則判斷而不是看總和(tmp_path):
    proj = tmp_path / "projects" / "-Users-u-Claude-demo"
    proj.mkdir(parents=True)
    (proj / "a.jsonl").write_text(
        _line("m1", H, 60_000) + _line("m2", H, 60_000) + _line("m3", H, 10, read=150_000), encoding="utf-8")
    out = transcript_scan.scan(cache_dir=tmp_path / "c", projects_dir=tmp_path / "projects")
    for models in (out["totals"]["today_by_model"], out["totals"]["week_by_model"]):
        assert models[H]["input_tokens"] == 120_000
        assert models[L]["cache_read_input_tokens"] == 150_000 and models[L]["input_tokens"] == 10
    history.rebuild(tmp_path / "h", tmp_path / "projects")
    (day,) = history.load(tmp_path / "h")["days"].values()
    assert day["by_model"][H]["input_tokens"] == 120_000
    assert day["by_model"][L]["cache_read_input_tokens"] == 150_000


def test_同一則回覆後來變長時只算在長輸入那邊(tmp_path):
    proj = tmp_path / "projects" / "-Users-u-Claude-demo"
    proj.mkdir(parents=True)
    f = proj / "a.jsonl"
    f.write_text(_line("m1", H, 90_000), encoding="utf-8")
    kw = dict(cache_dir=tmp_path / "c", projects_dir=tmp_path / "projects")
    transcript_scan.scan(**kw)
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(_line("m1", H, 190_000))
    models = transcript_scan.scan(**kw)["totals"]["today_by_model"]
    assert models[L]["input_tokens"] == 190_000
    assert models.get(H, _u())["input_tokens"] == 0


def test_長輸入金額是五倍():
    per, errors = pricing.estimate_cost_by_model({H: _u(1_000_000), L: _u(1_000_000)}, pricing.load_table())
    assert errors == []
    assert per[H] == pytest.approx(0.1) and per[L] == pytest.approx(0.5)
