"use strict";

const JOBS = ["scholar", "warrior", "hunter", "cleric", "merchant", "thief", "apothecary", "dancer"];
const STALE_MS = 5 * 60 * 1000;
// 順序＝動作長條由左到右的排列
const ACTIONS = ["rest", "blocked", "working"];
const HERDR_SEPARATOR = "__HERDR_LIVE__";
// macOS 沒有 timeout，用 perl 的 alarm 讓卡住的 hc 1 秒後放棄；
// 外層大括號的轉向是為了連 shell 自己印的 "Alarm clock" 一起丟掉
const COMMAND = `cat "$HOME/.cache/claude-usage-widget/state.json" 2>/dev/null; printf '\\n%s\\n' ${HERDR_SEPARATOR}; { /usr/bin/perl -e 'alarm 1; exec @ARGV' "$HOME/.local/bin/hc" ls --json; } 2>/dev/null; true`;

const isNumber = (value) => typeof value === "number" && Number.isFinite(value);
const isRecord = (value) => value !== null && typeof value === "object" && !Array.isArray(value);

function formatTokens(tokens) {
  if (tokens >= 1000000) return (tokens / 1000000).toFixed(2) + "M";
  if (tokens >= 1000) return (tokens / 1000).toFixed(1) + "K";
  return tokens.toString();
}

function formatUsd(value) {
  return "$" + (value !== null && value !== undefined ? value.toFixed(2) : "—");
}

function formatContextWindow(contextWindow) {
  if (contextWindow >= 1000000) return (contextWindow / 1000000) + "M";
  return (contextWindow / 1000) + "K";
}

function progressLevel(severity, percent) {
  if (severity === "critical" || percent >= 90) return "critical";
  if (severity === "warning" || percent >= 70) return "warning";
  return "normal";
}

function barPercent(percent) {
  if (typeof percent !== "number" || !Number.isFinite(percent)) return 0;
  return Math.min(100, Math.max(0, percent));
}

function parseState(text) {
  if (typeof text !== "string" || text.trim() === "") return null;
  try {
    const value = JSON.parse(text);
    return value !== null && typeof value === "object" && !Array.isArray(value)
      ? value
      : null;
  } catch (_) {
    return null;
  }
}

function normalizeState(input) {
  const source = input !== null && typeof input === "object" && !Array.isArray(input)
    ? input
    : {};
  const sourceCost = source.cost !== null && typeof source.cost === "object" && !Array.isArray(source.cost)
    ? source.cost
    : {};

  return Object.assign({}, source, {
    ok: typeof source.ok === "boolean" ? source.ok : false,
    errors: Array.isArray(source.errors) ? source.errors.slice() : [],
    limits: Array.isArray(source.limits) ? source.limits.filter(isRecord) : [],
    projects: Array.isArray(source.projects) ? source.projects.filter(isRecord) : [],
    sessions: Array.isArray(source.sessions) ? source.sessions.slice() : [],
    tools: Array.isArray(source.tools) ? source.tools.filter(isRecord) : [],
    daily: Array.isArray(source.daily) ? source.daily.filter(isRecord) : [],
    party: Array.isArray(source.party) ? source.party.filter(isRecord).slice(0, 8) : [],
    party_more: isNumber(source.party_more) && source.party_more > 0 ? source.party_more : 0,
    cost: Object.assign({}, sourceCost, {
      today_usd: Object.prototype.hasOwnProperty.call(sourceCost, "today_usd") ? sourceCost.today_usd : null,
      week_usd: Object.prototype.hasOwnProperty.call(sourceCost, "week_usd") ? sourceCost.week_usd : null,
      pricing_version: Object.prototype.hasOwnProperty.call(sourceCost, "pricing_version") ? sourceCost.pricing_version : null,
      by_model: Array.isArray(sourceCost.by_model) ? sourceCost.by_model.filter(isRecord) : [],
    }),
    generated_at: Object.prototype.hasOwnProperty.call(source, "generated_at") ? source.generated_at : null,
  });
}

function sessionPercentText(session) {
  if (!session || session.percent === null || session.percent === undefined ||
      session.context_window === null || session.context_window === undefined) {
    return "";
  }
  return session.percent + "% of " + formatContextWindow(session.context_window);
}

function idleText(lastActiveAt, nowMs) {
  if (typeof lastActiveAt !== "string") return "";
  const activeMs = Date.parse(lastActiveAt);
  if (Number.isNaN(activeMs)) return "";
  const seconds = (nowMs - activeMs) / 1000;
  if (seconds < 60) return "使用中";
  if (seconds < 3600) return "閒置 " + Math.floor(seconds / 60) + " 分";
  if (seconds < 86400) return "閒置 " + Math.floor(seconds / 3600) + " 時";
  return "閒置 " + Math.floor(seconds / 86400) + " 天";
}

function peerView(state) {
  if (state === null || typeof state !== "object" || Array.isArray(state)) return null;
  const peer = state.peer;
  if (peer === null || typeof peer !== "object" || Array.isArray(peer) || peer.ok !== true ||
      typeof peer.label !== "string" || peer.label.trim() === "" || !Array.isArray(peer.sessions)) {
    return null;
  }
  const sessions = peer.sessions.filter((session) =>
    session !== null && typeof session === "object" && !Array.isArray(session)
  ).slice(0, 3);
  return sessions.length > 0 ? { label: peer.label, sessions } : null;
}

function cameraFor(count) {
  if (count <= 3) return "near";
  return count <= 5 ? "mid" : "far";
}

function fireLevel(usedPercent) {
  if (!isNumber(usedPercent) || usedPercent >= 100) return 0;
  return 5 - Math.floor(Math.max(0, usedPercent) / 20);
}

function moonPoint(path, elapsedPercent) {
  if (!isNumber(elapsedPercent)) return null;
  const at = barPercent(elapsedPercent) / 100 * (path.length - 1);
  const i = Math.min(Math.floor(at), path.length - 2);
  return [0, 1].map((axis) => path[i][axis] + (path[i + 1][axis] - path[i][axis]) * (at - i));
}

// 特效開關：記在瀏覽器儲存區，讀不到就當作全開
const EFFECTS_KEY = "claude-usage-widget.effects";

function loadEffects(storage) {
  try {
    return storage.getItem(EFFECTS_KEY) !== "off";
  } catch (error) {
    return true;
  }
}

function saveEffects(storage, on) {
  try {
    storage.setItem(EFFECTS_KEY, on ? "on" : "off");
  } catch (error) {
    // 存不了只是下次開機會回到全開，不影響這次切換
  }
}

// 卡片大小：拉角落等比例縮放，倍率記在瀏覽器儲存區，讀不到就用原始大小
const SCALE_KEY = "claude-usage-widget.scale";
const MIN_SCALE = 0.6; // 再小字就看不清楚了
const MAX_SCALE = 2;
const SCREEN_MARGIN = 4;

function loadScale(storage) {
  try {
    const scale = Number(storage.getItem(SCALE_KEY));
    return Number.isFinite(scale) && scale > 0 ? scale : 1;
  } catch (error) {
    return 1;
  }
}

function saveScale(storage, scale) {
  try {
    storage.setItem(SCALE_KEY, String(scale));
  } catch (error) {
    // 存不了只是下次開機會回到原始大小，不影響這次調整
  }
}

// 桌面可用範圍：視窗大小，以及四邊被 Dock 蓋掉多少。每次重畫都重讀，換解析度或移動 Dock 會跟著變
function desktopArea(win) {
  const { innerWidth: width, innerHeight: height, screenX, screenY, screen } = win;
  const covered = (value) => (value > 0 ? value : 0); // 讀不到（NaN）就當作沒被蓋住
  const left = screen.availLeft - screenX;
  const top = screen.availTop - screenY;
  return { width, height, left: covered(left), right: covered(width - left - screen.availWidth), top: covered(top), bottom: covered(height - top - screen.availHeight) };
}

// 不能大到超出桌面或被 Dock 蓋住，否則角落的把手點不到就拉不回來
function fitScale(scale, card, position, area) {
  const corner = resizeCorner(position);
  const covered = (side) => (side in corner && area[side]) || 0;
  const maxWidth = area.width - (position.left ?? position.right ?? 0) - covered("left") - covered("right") - SCREEN_MARGIN;
  const maxHeight = area.height - (position.top ?? position.bottom ?? 0) - covered("top") - covered("bottom") - SCREEN_MARGIN;
  return Math.max(MIN_SCALE, Math.min(scale, MAX_SCALE, maxWidth / card.width, maxHeight / card.height));
}

// 卡片固定在 POSITION 那一角，把手在對角。等比例縮放時角落只能沿對角線走，取離滑鼠最近的那一點
function dragScale(start, dx, dy, card, position) {
  const x = position.left == null ? -dx : dx;
  const y = position.top == null ? -dy : dy;
  const change = (x * card.width + y * card.height) / (card.width ** 2 + card.height ** 2);
  return Math.round((start + change) * 1000) / 1000;
}

function resizeCorner(position) {
  return { [position.top == null ? "top" : "bottom"]: 0, [position.left == null ? "left" : "right"]: 0 };
}

function nextState(event, previous) {
  if (event.type === "SET_EFFECTS") return { ...previous, effects: event.effects };
  if (event.type === "SET_SCALE") return { ...previous, scale: event.scale };
  return { ...previous, output: event.output };
}

// 天色跟著電腦的時鐘走：白天、黃昏、晚上、半夜（城鎮熄燈）
function toneFor(date) {
  const hour = date.getHours();
  if (hour < 6) return "midnight";
  if (hour < 17) return "day";
  return hour < 19 ? "dusk" : "night";
}

// 白天是太陽、其他時段是月亮，都用位置表示這段時間過了多少。
// 不知道過了多少時月亮不畫，太陽則停在正中央：大白天沒有太陽很怪
function skyBody(tone, camera, elapsedPercent) {
  const sun = tone === "day";
  const point = moonPoint(camera.moon.path, sun && !isNumber(elapsedPercent) ? 50 : elapsedPercent);
  if (!point) return null;
  const size = camera.moon.size * (sun ? 1.8 : 1);
  return { kind: sun ? "sun" : "moon", size, point };
}

// 職業會拿來組檔名，不在名單內的一律換成該位子的預設職業
function memberJob(member, index) {
  return JOBS.includes(member.job) ? member.job : JOBS[index % JOBS.length];
}

// 指令輸出分兩段：state.json 與 Herdr。Herdr 那段只留位址與狀態，讀不懂就當沒有
function splitOutput(output) {
  const text = typeof output === "string" ? output : "";
  // 整行比對：JSON 字串裡不會有真的換行，所以內容含同樣字樣也不會切錯
  const mark = `\n${HERDR_SEPARATOR}\n`;
  const at = text.indexOf(mark);
  if (at < 0) return { state: text, live: null };
  const herdr = parseState(text.slice(at + mark.length));
  let live = null;
  if (herdr && Array.isArray(herdr.terminals)) {
    live = {};
    for (const t of herdr.terminals) {
      if (isRecord(t) && typeof t.address === "string") live[t.address] = ACTIONS.includes(t.status) ? t.status : "rest";
    }
  }
  return { state: text.slice(0, at), live };
}

// 來源優先序：Herdr、state.json 的 status、舊的 state
function memberAction(member, live) {
  if (live && Object.prototype.hasOwnProperty.call(live, member.address)) return live[member.address];
  if (ACTIONS.includes(member.status)) return member.status;
  return member.state === "active" ? "working" : "rest";
}

function activityText(member, action, nowMs) {
  if (action === "working") return "使用中";
  if (action === "blocked") return "需要你";
  const idle = idleText(member.last_active_at, nowMs);
  return idle === "使用中" ? "待命中" : idle;
}

// 每個動作一段：靜止時停在第一格，.fx-on 底下才逐格換
function actionCss(actions) {
  const shift = (frame, total) => `transform: translateX(-${(frame / total * 100).toFixed(4)}%);`;
  return Object.entries(actions).map(([job, states]) => {
    const total = ACTIONS.reduce((sum, action) => sum + states[action].length, 0);
    let first = 0;
    return ACTIONS.map((action) => {
      const name = `act-${job}-${action}`;
      const duration = states[action].reduce((a, b) => a + b, 0);
      let at = 0;
      const frames = states[action].map((ms, i) => {
        const frame = `${(at / duration * 100).toFixed(4)}% { ${shift(first + i, total)} }`;
        at += ms;
        return frame;
      });
      const css = [
        `.${name} { ${shift(first, total)} }`,
        `.fx-on .${name} { animation: ${name} ${duration}ms step-end infinite; }`,
        `@keyframes ${name} { ${frames.join(" ")} }`,
      ].join("\n");
      first += states[action].length;
      return css;
    }).join("\n");
  }).join("\n");
}

function sceneMembers(party, scene, live) {
  const slots = scene.cameras[cameraFor(party.length)].slots;
  const bottom = (placed) => placed.box[1] + placed.box[3];
  return party.slice(0, slots.length).map((member, i) => {
    const { box, side } = slots[i];
    const [x, y, w, h] = box;
    const u = w / 2; // 模型的一個單位；動作圖左右 ±1.6、上下 -.18～3.153，比人物框大
    const job = memberJob(member, i);
    return {
      member,
      job,
      action: memberAction(member, live),
      box,
      art: [x + w / 2 - 1.6 * u, y + h + 0.03 * u - 3.333 * u, 3.2 * u, 3.333 * u],
      sprite: `${job}-${side}.webp`,
    };
  }).sort((a, b) => bottom(a) - bottom(b)); // 腳越高＝站越後面，先畫才會被前排遮住
}

function durationText(minutes) {
  const total = Math.max(1, Math.round(minutes));
  const days = Math.floor(total / 1440);
  const hours = Math.floor(total % 1440 / 60);
  const parts = days > 0
    ? [`${days} 天`, hours && `${hours} 小時`]
    : [hours && `${hours} 小時`, total % 60 && `${total % 60} 分`];
  return parts.filter(Boolean).join(" ");
}

function forecastText(limit) {
  const forecast = limit.forecast;
  if (!isRecord(forecast)) return "";
  if (forecast.status === "early" && isNumber(forecast.early_minutes)) {
    return `照這速度，會提早 ${durationText(forecast.early_minutes)}用完`;
  }
  if (forecast.status === "ok" && isNumber(forecast.percent_at_reset)) {
    return `重置前約用到 ${Math.round(forecast.percent_at_reset)}%`;
  }
  return "";
}

// 額度列下方那一行：已經用完就不再談「會提早用完」
function limitNote(limit) {
  if (isNumber(limit.percent) && limit.percent >= 100) return { text: "⚠ 額度已用完", warn: true };
  const text = forecastText(limit);
  const warn = text !== "" && limit.forecast.status === "early";
  return { text: warn ? `⚠ ${text}` : text, warn };
}

function limitLevel(limit) {
  const level = progressLevel(limit.severity, barPercent(limit.percent));
  return level === "normal" && limitNote(limit).warn ? "warning" : level;
}

function resetText(limit) {
  const text = limit.resets_in_text;
  if (typeof text !== "string" || text === "") return "";
  return text.endsWith("後") ? `${text}重置` : text;
}

function sessionLimit(limits) {
  return limits.find((limit) => limit.kind === "session" || limit.label === "本次 session") || null;
}

// 版面只有三條的位置；API 多給時留第一條與用得最兇的兩條
function visibleLimits(limits) {
  if (limits.length <= 3) return limits;
  const top = limits.slice(1).sort((a, b) => barPercent(b.percent) - barPercent(a.percent)).slice(0, 2);
  return limits.filter((limit, i) => i === 0 || top.includes(limit));
}

// 有其他工具時：Claude 前兩條畫大列，其餘跟其他工具各縮成一行
function limitRows(limits, tools) {
  const rows = visibleLimits(limits);
  if (tools.length === 0) return { large: rows, small: [] };
  return { large: rows.slice(0, 2), small: rows.slice(2).concat(tools).slice(0, 3) };
}

const OLD_NUMBER_MS = 15 * 60 * 1000;
const DAY_NAMES = { "-1": "昨天", 0: "今天", 1: "明天", 2: "後天" };

// 一律用台灣時間，跟電腦時區無關
function clockText(value, nowMs) {
  const ms = typeof value === "string" ? Date.parse(value) : NaN;
  if (Number.isNaN(ms)) return "";
  const at = new Date(ms + 8 * 3600000);
  const days = Math.floor(at.getTime() / 86400000) - Math.floor((nowMs + 8 * 3600000) / 86400000);
  return `${DAY_NAMES[days] || `${at.getUTCMonth() + 1}/${at.getUTCDate()}`} ${at.toISOString().slice(11, 16)}`;
}

function resetClock(row, nowMs) {
  const at = clockText(row.resets_at, nowMs);
  if (at && Date.parse(row.resets_at) <= nowMs) return "已重置";
  return at && `${at} 重置`;
}

// 數字太久沒更新：重置時間仍然是準的，所以照常顯示，只把那一行調暗
function isOldNumber(row, nowMs) {
  return isNumber(row.percent) && nowMs - Date.parse(row.seen_at) > OLD_NUMBER_MS;
}

function seenClock(row, nowMs) {
  const at = isOldNumber(row, nowMs) ? clockText(row.seen_at, nowMs) : "";
  return at && `${at} 的數字`;
}

function smallNote(row, nowMs) {
  const note = limitNote(row);
  if (note.warn) return isNumber(row.percent) && row.percent >= 100 ? note : { text: "⚠ 會提早用完", warn: true };
  if (!isNumber(row.percent)) return { text: row.seen_at ? "已重置" : "查不到", warn: false };
  return { text: resetClock(row, nowMs), warn: false };
}

function smallTitle(row, nowMs) {
  const minutes = row.window_minutes;
  return [row.label, isNumber(row.percent) ? `已用 ${hpText(row.percent)}` : smallNote(row, nowMs).text,
    isNumber(minutes) && `額度週期 ${durationText(minutes)}`, resetClock(row, nowMs), seenClock(row, nowMs), limitNote(row).text,
  ].filter(Boolean).join("，");
}

function topModels(models) {
  if (models.length <= 3) return models;
  const rest = models.slice(2);
  const sum = (key) => {
    const values = rest.map((row) => row[key]).filter(isNumber);
    return values.length ? values.reduce((a, b) => a + b, 0) : null;
  };
  return models.slice(0, 2).concat({ model: "other", label: "其他", today_usd: sum("today_usd"), week_usd: sum("week_usd") });
}

function formatUsdShort(value) {
  if (!isNumber(value) || value < 10) return formatUsd(value);
  return "$" + String(Math.round(value)).replace(/\B(?=(\d{3})+$)/g, ",");
}

function hpText(hp) {
  return isNumber(hp) ? `${Math.round(hp)}%` : "—";
}

function hpLow(hp) {
  return isNumber(hp) && hp < 40;
}

function partyColumns(count) {
  return count > 4 ? 2 : 1;
}

function trendHeights(daily, maxHeight) {
  const values = daily.map((day) => isNumber(day.usd) && day.usd > 0 ? day.usd : 0);
  const max = Math.max(0, ...values);
  return values.map((value) => value === 0 ? 0 : Math.max(2, Math.round(value / max * maxHeight)));
}

function weekdayText(date) {
  // 只有日期的字串會被當成 UTC，所以也用 UTC 取星期，才不會差一天
  const day = new Date(`${date}T00:00:00Z`).getUTCDay();
  return Number.isNaN(day) ? "" : "日一二三四五六"[day];
}

function freshness(generatedAt, nowMs) {
  const at = typeof generatedAt === "string" ? Date.parse(generatedAt) : NaN;
  if (Number.isNaN(at)) return { stale: true, text: "⚠ 更新時間不明" };
  const taipei = (ms) => new Date(ms + 8 * 3600 * 1000).toISOString();
  const sameDay = taipei(at).slice(0, 10) === taipei(nowMs).slice(0, 10);
  const clock = (sameDay ? "" : taipei(at).slice(5, 10).replace("-", "/") + " ") + taipei(at).slice(11, 16);
  if (nowMs - at <= STALE_MS) return { stale: false, text: `更新：${clock}` };
  return { stale: true, text: `⚠ 資料停在 ${clock}，已 ${durationText((nowMs - at) / 60000)}沒更新` };
}

module.exports = {
  HERDR_SEPARATOR,
  COMMAND,
  splitOutput,
  memberAction,
  activityText,
  actionCss,
  cameraFor,
  fireLevel,
  moonPoint,
  toneFor,
  loadEffects,
  saveEffects,
  loadScale,
  saveScale,
  desktopArea,
  fitScale,
  dragScale,
  resizeCorner,
  nextState,
  skyBody,
  memberJob,
  sceneMembers,
  forecastText,
  limitNote,
  limitLevel,
  resetText,
  sessionLimit,
  visibleLimits,
  limitRows,
  smallNote,
  isOldNumber,
  smallTitle,
  topModels,
  formatUsdShort,
  hpText,
  hpLow,
  partyColumns,
  trendHeights,
  weekdayText,
  freshness,
  formatTokens,
  formatUsd,
  formatContextWindow,
  progressLevel,
  barPercent,
  parseState,
  normalizeState,
  sessionPercentText,
  idleText,
  peerView,
};
