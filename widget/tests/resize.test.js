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

test("不能被 Dock 蓋住：上限要扣掉把手那一側的 Dock", () => {
  // 實際桌面：3360×1890，選單列 30、Dock 86，Übersicht 視窗從選單列下方開始
  const win = { innerWidth: 3360, innerHeight: 1860, screenX: 0, screenY: 30, screen: { availLeft: 0, availTop: 30, availWidth: 3360, availHeight: 1774 } };
  const area = view.desktopArea(win);
  assert.deepEqual(area, { width: 3360, height: 1860, left: 0, right: 0, top: 0, bottom: 86 });
  const max = view.fitScale(9, CARD, topLeft, area);
  assert.ok(20 + 1000 * max <= 1774 && 20 + 1000 * max > 1760, String(max));
  // Dock 在右邊、而且是第二個螢幕（座標不是從 0 開始）
  const side = view.desktopArea({ innerWidth: 1000, innerHeight: 3000, screenX: 3360, screenY: -200, screen: { availLeft: 3360, availTop: -200, availWidth: 900, availHeight: 3000 } });
  assert.deepEqual(side, { width: 1000, height: 3000, left: 0, right: 100, top: 0, bottom: 0 });
  assert.ok(20 + 400 * view.fitScale(9, { width: 800, height: 1000 }, topLeft, side) <= 900);
  // 讀不到可用範圍就當作沒有 Dock，不能算出 NaN
  assert.deepEqual(view.desktopArea({ innerWidth: 1000, innerHeight: 900, screen: {} }), { width: 1000, height: 900, left: 0, right: 0, top: 0, bottom: 0 });
});

test("角落跟著滑鼠：停在離滑鼠最近的位置，不會衝過頭", () => {
  const corner = (dx, dy) => { const k = view.dragScale(1, dx, dy, CARD, topLeft) - 1; return [k * CARD.width, k * CARD.height]; };
  const near = (a, b) => a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) < 1.5, `${a} ${b}`));
  near(corner(0, 0), [0, 0]);
  near(corner(100, 250), [100, 250]);
  near(corner(-80, -200), [-80, -200]);
  for (const [dx, dy] of [[100, 100], [300, 300], [-100, -100], [100, 0], [0, 200]]) {
    const [x, y] = corner(dx, dy);
    assert.ok(Math.hypot(x, y) <= Math.hypot(dx, dy) + 1.5, `滑鼠移動 ${dx},${dy}，角落卻移動 ${x},${y}`);
    assert.ok(Math.abs((dx - x) * CARD.width + (dy - y) * CARD.height) < 2000, "要是離滑鼠最近的點");
  }
  assert.equal(view.dragScale(1, -100, -250, CARD, bottomRight), 1.25, "卡片靠右下時方向相反");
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
