// 旅人營地畫面的補充測試（契約在 tests/view_camp.test.js）。執行：node --test widget/tests/*.js
const test = require("node:test");
const assert = require("node:assert/strict");
const view = require("../claude-usage.widget/lib/view.js");
const scene = require("../claude-usage.widget/assets/scene.json");

const early = { status: "early", percent_at_reset: null, early_minutes: 57 };

test("後排先畫，且不改動傳入的隊伍順序", () => {
  const party = Array.from({ length: 8 }, (_, i) => ({ id: "s" + i, job: null }));
  const bottoms = view.sceneMembers(party, scene).map((p) => p.box[1] + p.box[3]);
  assert.deepEqual(bottoms, bottoms.slice().sort((a, b) => a - b));
  assert.equal(party[0].id, "s0");
});

test("額度用完就不說會提早用完", () => {
  assert.deepEqual(view.limitNote({ percent: 100, forecast: early }), { text: "⚠ 額度已用完", warn: true });
  assert.deepEqual(view.limitNote({ percent: 68, forecast: early }), { text: "⚠ 照這速度，會提早 57 分用完", warn: true });
  assert.deepEqual(view.limitNote({ percent: 5 }), { text: "", warn: false });
});

test("會提早用完就至少標橘，已達危險則維持紅", () => {
  assert.equal(view.limitLevel({ percent: 30, forecast: early }), "warning");
  assert.equal(view.limitLevel({ percent: 95, forecast: early }), "critical");
  assert.equal(view.limitLevel({ percent: 30 }), "normal");
});

test("提早時間為整數單位時不留尾巴空白", () => {
  const t = (m) => view.forecastText({ forecast: { ...early, early_minutes: m } });
  assert.equal(t(120), "照這速度，會提早 2 小時用完");
  assert.equal(t(2880), "照這速度，會提早 2 天用完");
  assert.equal(t(0), "照這速度，會提早 1 分用完");
});

test("重置文字", () => {
  assert.equal(view.resetText({ resets_in_text: "2 小時 15 分後" }), "2 小時 15 分後重置");
  assert.equal(view.resetText({ resets_in_text: "剛重置" }), "剛重置");
  assert.equal(view.resetText({}), "");
});

test("額度超過三條時留第一條與用最多的兩條，順序不變", () => {
  const limits = [1, 50, 2, 90].map((percent, i) => ({ label: "L" + i, percent }));
  assert.deepEqual(view.visibleLimits(limits).map((l) => l.label), ["L0", "L1", "L3"]);
});

test("舊 state 沒有 kind 也認得出本次 session", () => {
  assert.equal(view.sessionLimit([{ label: "Fable" }, { label: "本次 session", percent: 3 }]).percent, 3);
  assert.equal(view.sessionLimit([]), null);
});

test("金額簡寫", () => {
  assert.deepEqual([1312.44, 53, 0.4, null].map(view.formatUsdShort), ["$1,312", "$53", "$0.40", "$—"]);
});

test("星期不受時區影響", () => {
  assert.equal(view.weekdayText("2026-12-31"), "四");
  assert.equal(view.weekdayText("壞掉"), "");
});

test("超過 5 分鐘才算舊資料，時間以台灣時間顯示", () => {
  const now = Date.parse("2026-12-31T12:00:00+08:00");
  assert.deepEqual(view.freshness("2026-12-31T03:55:00Z", now), { stale: false, text: "更新：11:55" });
  assert.deepEqual(view.freshness("2026-12-30T23:00:00+08:00", now), { stale: true, text: "⚠ 資料停在 12/30 23:00，已 13 小時沒更新" });
  assert.equal(view.freshness(null, now).stale, true);
});

test("陣列混進不是物件的項目不會炸掉，隊伍最多 8 位", () => {
  const s = view.normalizeState({ limits: [null, { label: "a" }], projects: ["x"], daily: [3], cost: { by_model: [null] }, party: Array(9).fill({}).concat(null), party_more: -1 });
  assert.equal(s.limits.length, 1);
  assert.deepEqual([s.projects, s.daily, s.cost.by_model], [[], [], []]);
  assert.equal(s.party.length, 8);
  assert.equal(s.party_more, 0);
});
