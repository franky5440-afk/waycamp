"use strict";
// 動作圖與 Herdr 即時狀態。由 tests/test_view_camp.py 用 node --test 執行。
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const W = path.join(__dirname, "..", "widget", "claude-usage.widget");
const view = require(path.join(W, "lib", "view.js"));
const scene = require(path.join(W, "assets", "scene.json"));
const JOBS = ["scholar", "warrior", "hunter", "cleric", "merchant", "thief", "apothecary", "dancer"];
const STATES = ["rest", "blocked", "working"];
const S = view.HERDR_SEPARATOR;
const hc = (...t) => JSON.stringify({ terminals: t });

test("輸出分成 state 與 Herdr 兩段", () => {
  const out = view.splitOutput(`{"ok":true}\n${S}\n${hc({ address: "t1", agent: "claude-code", status: "working" })}\n`);
  assert.deepEqual(view.parseState(out.state), { ok: true });
  assert.deepEqual(out.live, { t1: "working" });
});

test("沒有 Herdr：只有 state 也照常", () => {
  for (const tail of ["", `\n${S}\n`, `\n${S}\n壞掉`, `\n${S}\n[]`, `\n${S}\n{"terminals":3}`, `\n${S}\nnull`]) {
    const out = view.splitOutput('{"ok":true}' + tail);
    assert.deepEqual(view.parseState(out.state), { ok: true }, tail);
    assert.equal(out.live, null, tail);
  }
  assert.equal(view.splitOutput(undefined).live, null);
  assert.equal(view.parseState(view.splitOutput("").state), null);
});

test("三種狀態：done、idle、沒有值、不認得的都當待機", () => {
  const live = view.splitOutput(`{}\n${S}\n` + hc({ address: "a", status: "working" }, { address: "b", status: "blocked" }, { address: "c", status: "done" },
    { address: "d", status: "idle" }, { address: "e", status: null }, { address: "f", status: "??" }, null, { address: 3, status: "working" })).live;
  assert.deepEqual({ ...live }, { a: "working", b: "blocked", c: "rest", d: "rest", e: "rest", f: "rest" });
});

test("動作來源順序：Herdr、Claude 自己寫的狀態、最近 5 分鐘有沒有動", () => {
  const act = (m, live) => view.memberAction(m, live);
  assert.equal(act({ address: "t1", status: "rest", state: "idle" }, { t1: "blocked" }), "blocked");
  assert.equal(act({ address: "t1", status: "rest", state: "active" }, {}), "rest", "Herdr 沒列出就往下退");
  assert.equal(act({ address: "t1", status: "working", state: "idle" }, null), "working");
  assert.equal(act({ address: null, status: null, state: "active" }, null), "working");
  assert.equal(act({ state: "idle" }, { t1: "working" }), "rest");
  assert.equal(act({ address: "constructor", state: "idle" }, {}), "rest");
  assert.equal(act({ status: "../x", state: "idle" }, null), "rest");
});

test("隊伍列的文字跟動作一致", () => {
  const now = Date.parse("2026-12-31T12:00:00+08:00"), at = "2026-12-31T11:50:00+08:00";
  assert.equal(view.activityText({ last_active_at: at }, "working", now), "使用中");
  assert.equal(view.activityText({ last_active_at: at }, "blocked", now), "需要你");
  assert.equal(view.activityText({ last_active_at: at }, "rest", now), "閒置 10 分");
  assert.equal(view.activityText({ last_active_at: "2026-12-31T11:59:50+08:00" }, "rest", now), "待命中", "剛停下來不可以還寫使用中");
});

test("規格表：八個職業三種動作，每格至少 60 毫秒、最多 9 格", () => {
  assert.deepEqual(Object.keys(scene.actions).sort(), JOBS.slice().sort());
  for (const job of JOBS) for (const st of STATES) {
    const ms = scene.actions[job][st];
    assert.ok(ms.length >= 2 && ms.length <= 9 && ms.every((v) => v >= 60), `${job}-${st}`);
  }
});

test("場景：每人帶動作與放大過的圖框，腳底對齊", () => {
  const party = JOBS.slice(0, 3).map((job, i) => ({ id: "s" + i, job, address: "t" + i, state: "idle" }));
  const placed = view.sceneMembers(party, scene, { t0: "blocked", t1: "working" });
  const by = Object.fromEntries(placed.map((p) => [p.member.id, p]));
  assert.deepEqual([by.s0.action, by.s1.action, by.s2.action], ["blocked", "working", "rest"]);
  // 人物框是左右 ±1、上下 -.15～2.85；動作圖是 ±1.6、-.18～3.153
  const { box, art } = by.s0, u = box[2] / 2, near = (a, b) => assert.ok(Math.abs(a - b) < 0.02, `${a} ${b}`);
  near(art[2], 3.2 * u); near(art[3], 3.333 * u);
  near(art[0] + art[2] / 2, box[0] + box[2] / 2);
  near(art[1] + art[3], box[1] + box[3] + 0.03 * u);
});

test("動作 CSS：動畫只掛在 .fx-on，關掉特效仍停在該動作的第一格", () => {
  const css = view.actionCss(scene.actions);
  for (const job of JOBS) {
    const counts = STATES.map((s) => scene.actions[job][s].length), total = counts.reduce((a, b) => a + b);
    STATES.forEach((st, k) => {
      const first = counts.slice(0, k).reduce((a, b) => a + b, 0);
      const name = `act-${job}-${st}`;
      const still = css.match(new RegExp(`(^|\\n)\\.${name} \\{ ([^}]*) \\}`));
      assert.ok(still, name);
      assert.ok(!/animation/.test(still[2]), "全關時不得有動畫");
      const shift = still[2].match(/translateX\((-?[\d.]+)%\)/);
      assert.ok(Math.abs(Number(shift[1]) + first / total * 100) < 0.01, `${name} 起始格`);
      const total_ms = scene.actions[job][st].reduce((a, b) => a + b);
      assert.ok(css.includes(`.fx-on .${name} { animation: ${name} ${total_ms}ms step-end infinite; }`), name);
      const frames = css.match(new RegExp(`@keyframes ${name} \\{(.*)\\}`))[1];
      assert.equal((frames.match(/translateX/g) || []).length, counts[k], "每格一個關鍵影格");
    });
  }
});
