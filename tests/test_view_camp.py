"""C 包：用 node 內建的測試工具跑 view.js 的契約，並檢查 index.jsx 的固定規則。"""
import hashlib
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
@pytest.mark.parametrize("name", ["view_camp", "view_herdr", "view_tools"])
def test_view_js_契約(name):
    r = subprocess.run(["node", "--test", str(ROOT / "tests" / f"{name}.test.js")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-4000:]


def test_美術檔齊全且不超過_8MB():
    a = WIDGET / "assets"
    per_tone = [f"{layer}-{c}" for layer in ("sky", "land") for c in ("near", "mid", "far")]
    per_tone += [f"{j}-{s}" for j in JOBS for s in "lr"]
    names = [f"{tone}/{n}" for tone in ("day", "dusk", "night", "midnight") for n in per_tone]
    names += [f"fire-{lv}-{f}" for lv in range(1, 6) for f in range(4)] + ["town"]
    names += [f"head-{j}" for j in JOBS]
    assert [n for n in names if not (a / f"{n}.webp").is_file()] == []
    assert sum(p.stat().st_size for p in a.rglob("*")) < 8_000_000
    town = json.loads((a / "scene.json").read_text(encoding="utf-8"))["town"]
    assert len(town["weeks"]) == 13 and all(len(w) == 7 for w in town["weeks"])


def test_圖片網址帶內容指紋_換圖時不會用到快取的舊圖():
    a = WIDGET / "assets"
    digest = hashlib.sha256()
    for p in sorted(a.rglob("*.webp"), key=lambda p: p.relative_to(a).as_posix()):
        digest.update(p.relative_to(a).as_posix().encode() + b"\0" + p.read_bytes())
    assert json.loads((a / "scene.json").read_text(encoding="utf-8")).get("version") == digest.hexdigest()[:12]
    src = (WIDGET / "index.jsx").read_text(encoding="utf-8")
    sources = re.findall(r"src=\{`([^`]*)`\}", src)
    assert len(sources) == 5 and all(s.endswith("?v=${scene.version}") for s in sources), sources


def test_特效全關時完全不動():
    """動畫會吃 CPU：每一條都只能掛在 .fx-on 底下，關掉才會真的停。"""
    src = (WIDGET / "index.jsx").read_text(encoding="utf-8")
    style = src[src.index("export const style"):]
    rules = [m.group(1).strip() for m in re.finditer(r"([^{}]+)\{[^{}]*animation(?:-name)?:(?! none)", style)]
    assert len(rules) >= 1 and "${view.actionCss(scene.actions)}" in style, "火焰與人物都要會動；人物的規則由 view_herdr.test.js 檢查"
    assert all(part.strip().startswith(".fx-on ") for r in rules for part in r.split(",")), rules
    assert "transition" not in style and "requestAnimationFrame" not in src and "setInterval" not in src
    assert ".flame.f0 { opacity: 1; }" in style, "不動的時候要留一張火焰"
    assert src.count("stopPropagation") == 1, "按開關不得順便打開報表"


def test_火焰踩在四分之一秒的節拍上():
    """火焰一秒最多重畫 4 次；人物的節奏照 scene.json 的規格。"""
    src = (WIDGET / "index.jsx").read_text(encoding="utf-8")
    frames = {name: [float(p) for p in re.findall(r"([\d.]+)%", body)]
              for name, body in re.findall(r"@keyframes (camp-[a-z]+) \{(.*?\})\s*\}", src)}
    used = re.findall(r"animation: (camp-[a-z]+) ([\d.]+)s step-end infinite", src)
    assert {n for n, _ in used} == set(frames) and len(used) == 1
    for name, seconds in used:
        for percent in frames[name]:
            assert (float(seconds) * percent / 100 / .25) % 1 == 0, (name, percent)
    delays = [float(d) for d in re.findall(r"animation-delay: (-?[\d.]+)s", src)]
    assert all((d / .25) % 1 == 0 for d in delays)


def test_index_jsx_規則():
    src = (WIDGET / "index.jsx").read_text(encoding="utf-8")
    assert re.search(r"export const CARD_HEIGHT = \d+;", src), "外框高度要是一個固定常數"
    assert "export const WIDTH = 372;" in src
    assert "<>" not in src, "Übersicht 內沒有 React 變數，不能用 <>…</>"
    assert "prefers-reduced-motion" in src
    assert "scene tone-${tone}" in src, "天色的 class 要有前綴，單用 day 會撞到 7 天長條的 .day"
    assert not re.search(r"https?://", src), "不得有對外連線"
    assert "dangerouslySetInnerHTML" not in src
    assert "export const command = view.COMMAND;" in src


def test_沒有_Herdr_時指令照常輸出_state(tmp_path):
    """widget 的指令要能在沒有 hc、hc 壞掉、hc 卡住時照常給出 state.json。"""
    src = (WIDGET / "index.jsx").read_text(encoding="utf-8")
    assert re.search(r"export const refreshFrequency = 2000\b", src)
    out = subprocess.run(["node", "-e", f"const v=require({json.dumps(str(WIDGET / 'lib' / 'view.js'))});process.stdout.write(v.COMMAND)"],
                         capture_output=True, text=True, check=True).stdout
    cache = tmp_path / ".cache/claude-usage-widget"
    cache.mkdir(parents=True)
    (cache / "state.json").write_text('{"ok":true}')
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    run = lambda: subprocess.run(["/bin/bash", "-c", out], capture_output=True, text=True, env=env, timeout=4)
    r = run()
    assert r.returncode == 0 and r.stdout.startswith('{"ok":true}') and r.stderr == ""
    hc = tmp_path / ".local/bin/hc"
    hc.parent.mkdir(parents=True)
    for body in ("echo 壞掉 >&2; exit 3", "exec sleep 30", 'echo "{\\"terminals\\":[]}"'):
        hc.write_text("#!/bin/sh\n" + body + "\n")
        hc.chmod(0o755)
        r = run()
        assert r.returncode == 0 and r.stdout.startswith('{"ok":true}') and r.stderr == "", body
    assert '{"terminals":[]}' in r.stdout


def test_額度區用_limitRows_分大列與單行():
    src = (WIDGET / "index.jsx").read_text(encoding="utf-8")
    for used in ("view.limitRows(", "view.smallNote(", "view.smallTitle(", "view.isOldNumber("):
        assert used in src, used
