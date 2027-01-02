// 拖拉角落調整大小：整張卡片等比例縮放。執行：node --test widget/tests/*.js
const test = require("node:test");
const assert = require("node:assert/strict");
const view = require("../claude-usage.widget/lib/view.js");

const CARD = { width: 400, height: 1000 };
const topLeft = { top: 20, left: 20 };
const bottomRight = { bottom: 20, right: 20 };
const big = { width: 3360, height: 1860 };

test("大小會記住，沒存過、存壞了、不能存都回到原始大小", () => {
  const box = {};
  const storage = { getItem: (k) => (k in box ? box[k] : null), setItem: (k, v) => { box[k] = String(v); } };
  assert.equal(view.loadScale(storage), 1);
  view.saveScale(storage, 1.25);
  assert.equal(view.loadScale(storage), 1.25);
  for (const bad of ["abc", "", "0", "-1", "Infinity"]) {
    for (const k of Object.keys(box)) box[k] = bad;
    assert.equal(view.loadScale(storage), 1, bad);
  }
  const broken = { getItem() { throw new Error("x"); }, setItem() { throw new Error("x"); } };
  assert.equal(view.loadScale(broken), 1);
  view.saveScale(broken, 1.5);
  assert.equal(view.loadScale(undefined), 1);
});

test("大小有上下限，而且角落的把手一定留在螢幕內", () => {
  assert.equal(view.fitScale(1, CARD, topLeft, big), 1);
  assert.equal(view.fitScale(0.1, CARD, topLeft, big), 0.6);
  const max = view.fitScale(9, CARD, topLeft, big);
  assert.ok(max > 1.8 && 20 + 1000 * max <= 1860, String(max));
  assert.equal(view.fitScale(9, CARD, topLeft, { width: 9999, height: 9999 }), 2);
  const narrow = view.fitScale(9, CARD, bottomRight, { width: 500, height: 9999 });
  assert.ok(20 + 400 * narrow <= 500, String(narrow));
  assert.ok(20 + 1000 * view.fitScale(1, CARD, topLeft, { width: 1440, height: 870 }) <= 870, "小螢幕自動縮到放得下");
});

test("往外拉變大、往內推變小，橫拉直拉斜拉都跟著滑鼠", () => {
  const drag = (dx, dy, position = topLeft) => view.dragScale(1, dx, dy, CARD, position);
  assert.equal(drag(0, 0), 1);
  assert.equal(drag(100, 0), 1.25);
  assert.equal(drag(0, 250), 1.25);
  assert.equal(drag(100, 250), 1.25);
  assert.equal(drag(-100, 0), 0.75);
  assert.equal(drag(0, -250), 0.75);
  // 卡片靠右下時把手在左上角，方向相反
  assert.equal(drag(-100, -250, bottomRight), 1.25);
  assert.equal(drag(100, 0, bottomRight), 0.75);
});

test("把手在固定點的對角", () => {
  assert.deepEqual(view.resizeCorner(topLeft), { bottom: 0, right: 0 });
  assert.deepEqual(view.resizeCorner(bottomRight), { top: 0, left: 0 });
  assert.deepEqual(view.resizeCorner({ top: 20, right: 20 }), { bottom: 0, left: 0 });
});

test("改大小、切特效、更新資料互不影響", () => {
  const before = { output: "舊", effects: false, scale: 1 };
  const after = view.nextState({ type: "SET_SCALE", scale: 1.3 }, before);
  assert.deepEqual(after, { output: "舊", effects: false, scale: 1.3 });
  assert.deepEqual(view.nextState({ type: "UB/COMMAND_RAN", output: "新" }, after), { output: "新", effects: false, scale: 1.3 });
  assert.equal(view.nextState({ type: "SET_EFFECTS", effects: true }, after).scale, 1.3);
});
