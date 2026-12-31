"""報表頁契約之外的邊界。"""
import json
import re
from datetime import date

from collector import pricing, report
from tests.test_report import ASSETS, M, TODAY, _day, _page, _u


def test_輸出不受字典順序影響():
    days = {"2026-12-30": _day(5, {"a": 1, "b": 1}), "2026-12-31": _day(10, {"c": 1})}
    flipped = {k: {"by_model": v["by_model"], "projects": dict(reversed(list(v["projects"].items())))}
               for k, v in reversed(list(days.items()))}
    table = pricing.load_table()
    assert report.render_html(days, table, TODAY, ASSETS) == report.render_html(flipped, table, TODAY, ASSETS)


def test_沒有價格的模型有說明且名稱跳脫():
    p = _page({"2026-12-31": {"by_model": {M: _u(1_000_000), "x<b>": _u(5), "zero": _u(0)}, "projects": {}}})
    assert "未計入金額：x&lt;b&gt;</p>" in p.html
    assert "zero" not in p.html


def test_今天沒資料時選最近有資料的一天():
    p = _page({"2026-12-20": _day(5), "2026-12-28": _day(1)})
    assert [d for d, a in p.win.items() if "sel" in a["class"].split()] == ["2026-12-28"]


def test_剛好四分之三不因浮點誤差進級():
    days = {"2026-12-30": _day(0.3), "2026-12-31": {"by_model": {M: _u(11250), "claude-sonnet-5-6": _u(7500)}, "projects": {}}}
    assert _page(days).win["2026-12-30"]["data-level"] == "4"
    assert _page({"2026-12-30": _day(75), "2026-12-31": _day(100)}).win["2026-12-30"]["data-level"] == "3"


def test_怪的用量與專案值跳過():
    day = {"by_model": {M: "壞", "claude-sonnet-5-6": {"output_tokens": "9"}}, "projects": {"a": "x", "b": None, "c": 3}}
    p = _page({"2026-12-31": day})
    assert "c" in p.text["projects"] and "100.0%" in p.text["projects"]


def test_scene_json_壞掉仍有窗戶(tmp_path):
    (tmp_path / "scene.json").write_text("{", encoding="utf-8")
    assert len(_page({"2026-12-31": _day(1)}, assets=tmp_path).win) == 88


def test_月份標籤():
    html = _page({}).html
    assert re.findall(r">(\d+) 月</span>", html) == ["10", "11", "12"]
    # 2027-01-21 往前 12 週從 10-26 起，10 月只佔一週，不標
    html = report.render_html({}, pricing.load_table(), date(2027, 1, 21), ASSETS)
    assert re.findall(r">(\d+) 月</span>", html) == ["11", "12", "1"]


def test_未來日期的紀錄不計入():
    p = _page({"2026-12-31": _day(10), "2027-01-01": _day(9999)})
    assert "$10.00" in p.text["kpi-30d"] and "12 月 31 日" in p.text["kpi-max"]


def test_明細資料區的顯示名也要跳脫():
    table = {"version": "t", "models": {"m": {**pricing.load_table()["models"][M], "display": "</script><b>"}}}
    html = report.render_html({"2026-12-31": _day(10, model="m")}, table, TODAY, ASSETS)
    assert html.count("</script>") == 2
