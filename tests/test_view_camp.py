"""C 包：用 node 內建的測試工具跑 view.js 的契約，並檢查 index.jsx 的固定規則。"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WIDGET = ROOT / "widget" / "claude-usage.widget"
JOBS = "scholar warrior hunter cleric merchant thief apothecary dancer".split()


@pytest.mark.skipif(not shutil.which("node"), reason="需要 node")
def test_view_js_契約():
    r = subprocess.run(["node", "--test", str(ROOT / "tests" / "view_camp.test.js")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-4000:]


def test_美術檔齊全且不超過_3MB():
    a = WIDGET / "assets"
    per_tone = [f"{layer}-{c}" for layer in ("sky", "land") for c in ("near", "mid", "far")]
    per_tone += [f"{j}-{s}" for j in JOBS for s in "lr"]
    names = [f"{tone}/{n}" for tone in ("day", "dusk", "night", "midnight") for n in per_tone]
    names += [f"fire-{lv}-{f}" for lv in range(1, 6) for f in range(4)] + ["town"]
    names += [f"head-{j}" for j in JOBS]
    assert [n for n in names if not (a / f"{n}.webp").is_file()] == []
    assert sum(p.stat().st_size for p in a.rglob("*")) < 3_000_000
    town = json.loads((a / "scene.json").read_text(encoding="utf-8"))["town"]
    assert len(town["weeks"]) == 13 and all(len(w) == 7 for w in town["weeks"])


def test_index_jsx_規則():
    src = (WIDGET / "index.jsx").read_text(encoding="utf-8")
    assert re.search(r"export const CARD_HEIGHT = \d+;", src), "外框高度要是一個固定常數"
    assert "export const WIDTH = 372;" in src
    assert "<>" not in src, "Übersicht 內沒有 React 變數，不能用 <>…</>"
    assert "prefers-reduced-motion" in src
    assert "scene tone-${tone}" in src, "天色的 class 要有前綴，單用 day 會撞到 7 天長條的 .day"
    assert not re.search(r"https?://", src), "不得有對外連線"
    assert "dangerouslySetInnerHTML" not in src
    assert re.search(r"export const command = `cat ", src), "widget 只讀 state.json，不執行 collector"
