"""D 包：報表頁「夜晚小鎮」。一扇窗一天、一棟樓一週，共 13 週。"""
import json
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path

import pytest

from collector import pricing, report

ASSETS = Path(__file__).resolve().parent.parent / "widget" / "claude-usage.widget" / "assets"
TODAY = date(2026, 12, 31)  # 星期四
M = "claude-opus-5-6"       # output 每百萬 20 美元


def _u(out):
    return {"input_tokens": 0, "output_tokens": out, "cache_creation_input_tokens": 0,
            "cache_creation_1h_input_tokens": 0, "cache_read_input_tokens": 0}


def _day(usd, projects=None, model=M):
    return {"by_model": {model: _u(int(usd / 20 * 1_000_000))}, "projects": projects or {}}


class _P(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.text, self._id, self._raw, self.raw = [], {}, None, None, {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.append((tag, a))
        if a.get("id"):
            self._id = a["id"]
        if tag in ("script", "style"):
            self._raw = a.get("id") or tag

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._raw = None

    def handle_data(self, data):
        if self._raw:
            self.raw[self._raw] = self.raw.get(self._raw, "") + data
        elif self._id:
            self.text[self._id] = self.text.get(self._id, "") + data


def _page(days, assets=ASSETS):
    html = report.render_html(days, pricing.load_table(), TODAY, assets)
    p = _P()
    p.feed(html)
    p.html = html
    p.win = {a["data-date"]: a for t, a in p.tags if "data-date" in a}
    return p


def test_窗戶涵蓋十三週且未來的日子沒有窗():
    p = _page({"2026-12-31": _day(10)})
    first = date(2026, 10, 5)  # 本週一 12-28 往前 12 週
    assert sorted(p.win) == [(first + timedelta(days=i)).isoformat() for i in range((TODAY - first).days + 1)]
    assert all(t == "button" for t, a in p.tags if "data-date" in a), "鍵盤也要能操作"


def test_窗戶位置取自_scene_json():
    weeks = json.loads((ASSETS / "scene.json").read_text(encoding="utf-8"))["town"]["weeks"]
    p = _page({"2026-12-31": _day(10)})
    style = p.win["2026-12-31"]["style"].replace(" ", "")
    x, y = weeks[12][3]  # 最後一棟、星期四；座標是窗戶中心，窗戶 27×20
    assert f"left:{x - 13.5:.1f}px" in style and f"top:{y - 10:.1f}px" in style


def test_亮度分五級以最高那天為準():
    days = {f"2026-12-{d}": _day(v) for d, v in {20: 100, 21: 75.1, 22: 75, 23: 50, 24: 25, 25: 0.1, 26: 0}.items()}
    lv = {d[-2:]: a["data-level"] for d, a in _page(days).win.items()}
    assert [lv[k] for k in ("20", "21", "22", "23", "24", "25", "26", "27")] == ["4", "4", "3", "2", "1", "1", "0", "0"]


def test_頁面範圍外的高用量不影響亮度():
    assert _page({"2026-01-01": _day(9999), "2026-12-30": _day(5)}).win["2026-12-30"]["data-level"] == "4"


def test_近三十天摘要():
    days = {"2026-12-01": _day(500), "2026-12-02": _day(30), "2026-12-19": _day(60), "2026-12-31": _day(30)}
    p = _page(days)
    assert "$120" in p.text["kpi-30d"], "12-02～12-31 共 30 天，12-01 不算"
    assert "$4.00" in p.text["kpi-avg"]
    assert "12 月 19 日" in p.text["kpi-max"] and "$60.00" in p.text["kpi-max"]


def test_剛開始用時平均只除以有紀錄以來的天數():
    p = _page({"2026-12-30": _day(10), "2026-12-31": _day(20)})
    assert "$15.00" in p.text["kpi-avg"]


def test_專案排行顯示占比而不是編造金額():
    projects = {f"p{i}": n for i, n in enumerate([400, 200, 150, 100, 80, 50, 20])}
    p = _page({"2026-12-31": _day(10, projects), "2026-11-01": _day(10, {"太舊": 9999})})
    t = p.text["projects"]
    assert "p0" in t and "40.0%" in t and "p4" in t
    assert "p5" not in t and "其他" in t and "7.0%" in t
    assert "太舊" not in t and "$" not in t


def test_明細資料與長輸入價合併():
    day = {"by_model": {"claude-haiku-5-5": _u(1_000_000), "claude-haiku-5-5#long": _u(1_000_000), M: _u(1_000_000)}, "projects": {}}
    p = _page({"2026-12-31": day})
    data = json.loads(p.raw["data"])
    d = data["2026-12-31"]
    assert d["usd"] == pytest.approx(23.0)
    assert d["models"] == [["Opus 5.6", 20.0], ["Haiku 5.5", 3.0]]


def test_惡意名稱不得變成標籤或跳出資料區():
    evil = '</script><img src=x onerror=alert(1)>'
    p = _page({"2026-12-31": {"by_model": {M: _u(1_000_000), evil: _u(5)}, "projects": {evil: 5}}})
    assert not any("onerror" in a for _, a in p.tags)
    assert sum(t == "script" for t, _ in p.tags) == 2
    json.loads(p.raw["data"])
    assert "innerHTML" not in p.raw["script"], "明細一律用 textContent 填"


def test_離線可看且圖內嵌():
    p = _page({"2026-12-31": _day(10)})
    assert "http://" not in p.html and "https://" not in p.html
    assert any(a.get("src", "").startswith("data:image/webp;base64,") for t, a in p.tags if t == "img")
    assert 'lang="zh-Hant"' in p.html and "估算" in p.html


def test_沒有資料與沒有圖都不炸(tmp_path):
    assert "尚無歷史資料" in _page({}).html
    p = _page({"2026-12-31": _day(10)}, assets=tmp_path)
    assert "$10.00" in p.html, "圖檔不見時至少數字還在"


def test_帳本怪資料跳過():
    p = _page({"亂寫": _day(5), "2026-12-30": None, "2026-12-29": {"by_model": None}, "2026-12-31": _day(10)})
    assert p.win["2026-12-31"]["data-level"] == "4"
