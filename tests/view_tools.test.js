"use strict";
// 其他工具的額度列（SPEC §15.3）。由 tests/test_view_camp.py 用 node --test 執行。
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const view = require(path.join(__dirname, "..", "widget", "claude-usage.widget", "lib", "view.js"));

const claude = (n) => ["本次 session", "本週全部模型", "Fable", "別的"].slice(0, n).map((label, i) => ({ label, kind: i ? "weekly_x" : "session", percent: 10 * i }));
const tool = (id) => ({ id, label: id, percent: 50 });
const names = (rows) => rows.map((r) => r.label);

test("有其他工具：前兩條大、其餘單行，最多三行", () => {
  const { large, small } = view.limitRows(claude(3), [tool("codex"), tool("antigravity")]);
  assert.deepEqual(names(large), ["本次 session", "本週全部模型"]);
  assert.deepEqual(names(small), ["Fable", "codex", "antigravity"]);
  assert.deepEqual(names(view.limitRows(claude(2), [tool("codex")]).small), ["codex"]);
  assert.equal(view.limitRows(claude(4), [tool("codex"), tool("antigravity"), tool("x")]).small.length, 3);
  assert.deepEqual(view.limitRows([], [tool("codex")]), { large: [], small: [tool("codex")] });
});

test("沒有其他工具時跟原本一模一樣", () => {
  for (let n = 0; n <= 4; n++) assert.deepEqual(view.limitRows(claude(n), []), { large: view.visibleLimits(claude(n)), small: [] });
});

const NOW = Date.parse("2026-12-31T16:00:00+08:00");
const row = (o) => ({ label: "x", percent: 50, resets_at: "2027-01-01T11:27:10+08:00", seen_at: "2026-12-31T15:59:00+08:00", ...o });
const note = (o) => view.smallNote(row(o), NOW);

test("單行右側文字：重置時間", () => {
  const at = (resets_at) => note({ resets_at }).text;
  assert.equal(at("2026-12-31T23:59:59+08:00"), "今天 23:59 重置");
  assert.equal(at("2027-01-01T00:00:00+08:00"), "明天 00:00 重置");
  assert.equal(at("2027-01-02T01:00:00+08:00"), "後天 01:00 重置");
  assert.equal(at("2027-01-03T09:05:00+08:00"), "1/3 09:05 重置");
  assert.equal(at("2026-12-31T17:00:00Z"), "明天 01:00 重置");
  assert.equal(note({}).warn, false);
});

test("數字舊了照樣顯示重置時間，另外標記要調暗", () => {
  const old = (seen_at) => view.isOldNumber(row({ seen_at }), NOW);
  assert.equal(note({ seen_at: "2026-12-30T22:28:56+08:00" }).text, "明天 11:27 重置");
  assert.equal(old("2026-12-31T15:45:00+08:00"), false);
  assert.equal(old("2026-12-31T15:44:59+08:00"), true);
  for (const none of [undefined, null, "亂寫"]) assert.equal(old(none), false, "Claude 的額度沒有 seen_at");
  assert.equal(view.isOldNumber(row({ percent: null, seen_at: "2026-12-30T22:28:56+08:00" }), NOW), false, "沒有數字就沒有舊不舊");
});

test("提示裡的資料時間", () => {
  const at = (seen_at) => view.smallTitle(row({ seen_at }), NOW);
  assert.ok(at("2026-12-31T15:44:59+08:00").includes("今天 15:44 的數字"));
  assert.ok(at("2026-12-29T22:28:56+08:00").includes("12/29 22:28 的數字"));
  assert.doesNotMatch(at("2026-12-31T15:45:00+08:00"), /的數字/);
});

test("沒有數字時講原因", () => {
  assert.equal(note({ percent: null, resets_at: null }).text, "已重置");
  assert.equal(note({ percent: null, resets_at: null, seen_at: null }).text, "查不到");
});

test("重置時間已經過了就說已重置", () => {
  assert.equal(note({ resets_at: "2026-12-31T15:59:59+08:00" }).text, "已重置");
  assert.equal(note({ resets_at: "2026-12-31T10:00:00+08:00", seen_at: undefined }).text, "已重置");
  assert.doesNotMatch(view.smallTitle(row({ resets_at: "2026-12-31T10:00:00+08:00" }), NOW), /10:00 重置/);
});

test("用完或會提早用完要警告，舊數字也一樣", () => {
  const old = "2026-12-30T22:28:56+08:00";
  assert.deepEqual(note({ percent: 100, seen_at: old }), { text: "⚠ 額度已用完", warn: true });
  const early = { status: "early", percent_at_reset: null, early_minutes: 57 };
  assert.deepEqual(note({ forecast: early }), { text: "⚠ 會提早用完", warn: true });
});

test("時間壞掉不出現 NaN", () => {
  for (const bad of ["", "亂寫", null, 5, undefined]) {
    assert.equal(note({ resets_at: bad }).text, "");
    assert.doesNotMatch(note({ seen_at: bad }).text, /NaN|undefined/);
  }
});

test("滑鼠移上去看得到完整資訊", () => {
  const t = view.smallTitle(row({ label: "Codex", percent: 95, window_minutes: 43200, seen_at: "2026-12-30T22:28:56+08:00" }), NOW);
  for (const part of ["Codex", "已用 95%", "30 天", "明天 11:27 重置", "昨天 22:28 的數字"]) assert.ok(t.includes(part), part);
  const fable = view.smallTitle({ label: "Fable", percent: 17, resets_at: "2027-01-02T01:00:00+08:00", forecast: { status: "ok", percent_at_reset: 21.1, early_minutes: null } }, NOW);
  assert.ok(fable.includes("重置前約用到 21%"), "單行放不下的預估放這裡");
  assert.doesNotMatch(fable, /undefined|null|NaN/);
  assert.ok(view.smallTitle(row({ window_minutes: 300 }), NOW).includes("5 小時"));
});

test("舊 state 沒有 tools，壞的也濾掉", () => {
  assert.deepEqual(view.normalizeState({ ok: true }).tools, []);
  assert.deepEqual(view.normalizeState({ tools: "x" }).tools, []);
  assert.deepEqual(view.normalizeState({ tools: [null, 3, tool("codex")] }).tools, [tool("codex")]);
});
