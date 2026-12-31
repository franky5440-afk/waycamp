"use strict";
// C 包：桌面畫面的純邏輯。由 tests/test_view_camp.py 用 node --test 執行。
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const W = path.join(__dirname, "..", "widget", "claude-usage.widget");
const view = require(path.join(W, "lib", "view.js"));
const scene = require(path.join(W, "assets", "scene.json"));

test("人多鏡頭拉遠", () => {
  assert.deepEqual([0, 1, 3, 4, 5, 6, 8, 20].map(view.cameraFor), ["near", "near", "near", "mid", "mid", "far", "far", "far"]);
});

test("營火大小＝剩餘額度，用完就熄滅", () => {
  assert.deepEqual([0, 19.9, 20, 40, 79.9, 80, 99.9, 100, 130].map(view.fireLevel), [5, 5, 4, 3, 2, 1, 1, 0, 0]);
  for (const bad of [null, undefined, NaN, "50"]) assert.equal(view.fireLevel(bad), 0);
});

test("月亮沿軌跡內插", () => {
  const p = [[0, 10], [10, 0], [20, 10]];
  assert.deepEqual(view.moonPoint(p, 0), [0, 10]);
  assert.deepEqual(view.moonPoint(p, 25), [5, 5]);
  assert.deepEqual(view.moonPoint(p, 100), [20, 10]);
  assert.deepEqual(view.moonPoint(p, 140), [20, 10]);
  assert.equal(view.moonPoint(p, null), null);
});

const JOBS = ["scholar", "warrior", "hunter", "cleric", "merchant", "thief", "apothecary", "dancer"];
const party = (n) => JOBS.slice(0, n).map((job, i) => ({ id: "s" + i, project: "p" + i, job, hp: 50, state: "active", last_active_at: null, host: null }));

test("第 i 位隊員站第 i 個位子", () => {
  for (let n = 0; n <= 8; n++) {
    const slots = scene.cameras[view.cameraFor(n)].slots;
    const placed = view.sceneMembers(party(n), scene);
    assert.equal(placed.length, n);
    for (const p of placed) {
      const i = Number(p.member.id.slice(1));
      assert.deepEqual(p.box, slots[i].box);
      assert.equal(p.sprite, `${JOBS[i]}-${slots[i].side}.webp`);
    }
  }
});

test("特效開關：預設全開，按了會記住，讀寫失敗也不能壞", () => {
  const box = {};
  const storage = { getItem: (k) => (k in box ? box[k] : null), setItem: (k, v) => { box[k] = v; } };
  assert.equal(view.loadEffects(storage), true);
  view.saveEffects(storage, false);
  assert.equal(view.loadEffects(storage), false);
  view.saveEffects(storage, true);
  assert.equal(view.loadEffects(storage), true);
  const broken = { getItem() { throw new Error("x"); }, setItem() { throw new Error("x"); } };
  assert.equal(view.loadEffects(broken), true);
  view.saveEffects(broken, false);
  assert.equal(view.loadEffects(undefined), true);
});

test("切換特效不丟資料，更新資料不動特效", () => {
  const before = { output: "舊", effects: true };
  const off = view.nextState({ type: "SET_EFFECTS", effects: false }, before);
  assert.deepEqual(off, { output: "舊", effects: false });
  assert.deepEqual(view.nextState({ type: "UB/COMMAND_RAN", output: "新" }, off), { output: "新", effects: false });
  assert.equal(before.effects, true);
});

test("依真實時間換四種天色", () => {
  const at = (h, m = 0) => view.toneFor(new Date(2026, 11, 31, h, m));
  assert.deepEqual([at(6), at(12), at(16, 59)], ["day", "day", "day"]);
  assert.deepEqual([at(17), at(18, 59)], ["dusk", "dusk"]);
  assert.deepEqual([at(19), at(23, 59)], ["night", "night"]);
  assert.deepEqual([at(0), at(5, 59)], ["midnight", "midnight"]);
});

test("白天一定有太陽，月亮不知道位置就不畫", () => {
  const camera = scene.cameras.near;
  const box = (tone, elapsed) => view.skyBody(tone, camera, elapsed);
  assert.equal(box("night", null), null);
  assert.deepEqual(box("day", null), box("day", 50));
  assert.ok(box("day", 50).size > box("night", 50).size * 1.5, "大太陽");
  assert.notDeepEqual(box("day", 10).point, box("day", 90).point);
  for (const c of Object.values(scene.cameras)) {
    const top = view.skyBody("day", c, 50);
    assert.ok(top.point[1] - top.size / 2 >= 0, "太陽不得被畫面上緣切掉");
  }
});

test("不認得的職業不得拿來組檔名", () => {
  const bad = [{ ...party(1)[0], job: "../../x" }, party(2)[1]];
  const out = view.sceneMembers(bad, scene);
  assert.ok(out.every((p) => JOBS.some((j) => p.sprite.startsWith(j + "-"))));
});

test("預估文字", () => {
  const t = (f) => view.forecastText({ forecast: f });
  assert.equal(t({ status: "early", percent_at_reset: null, early_minutes: 57 }), "照這速度，會提早 57 分用完");
  assert.equal(t({ status: "early", percent_at_reset: null, early_minutes: 125 }), "照這速度，會提早 2 小時 5 分用完");
  assert.equal(t({ status: "early", percent_at_reset: null, early_minutes: 3060 }), "照這速度，會提早 2 天 3 小時用完");
  assert.equal(t({ status: "ok", percent_at_reset: 72.4, early_minutes: null }), "重置前約用到 72%");
  assert.equal(t({ status: "unknown", percent_at_reset: null, early_minutes: null }), "");
  assert.equal(view.forecastText({}), "");
});

test("模型最多三列，多的併成其他", () => {
  const m = (n) => Array.from({ length: n }, (_, i) => ({ model: "m" + i, label: "M" + i, today_usd: i + 1, week_usd: 10 - i }));
  assert.deepEqual(view.topModels(m(3)).map((r) => r.label), ["M0", "M1", "M2"]);
  const five = view.topModels(m(5));
  assert.deepEqual(five.map((r) => r.label), ["M0", "M1", "其他"]);
  assert.equal(five[2].today_usd, 12);
  assert.equal(five[2].week_usd, 21);
  assert.deepEqual(view.topModels([]), []);
});

test("血量文字與低血量", () => {
  assert.equal(view.hpText(null), "—");
  assert.equal(view.hpText(38), "38%");
  assert.deepEqual([0, 39, 40, 100, null].map(view.hpLow), [true, true, false, false, false]);
});

test("5 人以上雙欄", () => {
  assert.deepEqual([0, 4, 5, 8].map(view.partyColumns), [1, 1, 2, 2]);
});

test("舊版 state 沒有新欄位也能畫", () => {
  const s = view.normalizeState({ ok: true });
  assert.deepEqual(s.party, []);
  assert.deepEqual(s.daily, []);
  assert.equal(s.party_more, 0);
});

test("7 天走勢的長條高度", () => {
  assert.deepEqual(view.trendHeights([{ usd: 0 }, { usd: 5 }, { usd: 10 }], 40), [0, 20, 40]);
  assert.deepEqual(view.trendHeights([{ usd: 0 }, { usd: 0 }], 40), [0, 0]);
  assert.ok(view.trendHeights([{ usd: 0.01 }, { usd: 100 }], 40)[0] >= 2, "有用量就看得到一點點");
});
