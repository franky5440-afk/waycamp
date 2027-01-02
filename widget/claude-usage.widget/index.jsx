import { run } from "uebersicht";
import * as view from "./lib/view";
import scene from "./assets/scene.json";

export const WIDTH = 372;
// 外框永遠這麼高：內容變多時由各區塊自己讓位，不撐高卡片
export const CARD_HEIGHT = 1011;
// 桌面位置（px）。大小可以拉角落調整，位置不行，要換位置就改這裡，
// 例如右下角改成 { bottom: 20, right: 20 }
export const POSITION = { top: 20, left: 20 };
export const refreshFrequency = 2000;

// collector 改由 launchd 執行；widget 在這裡只讀 state.json 與 Herdr 的即時狀態
export const command = view.COMMAND;
const OPEN_REPORT = 'open "$HOME/.cache/claude-usage-widget/report.html"';

// 特效（火焰、人物動作）全開或全關；window.localStorage 會記住選擇
const storage = () => { try { return window.localStorage; } catch (error) { return undefined; } };
export const initialState = { output: "", effects: view.loadEffects(storage()), scale: view.loadScale(storage()) };
export const updateState = view.nextState;

// 圖片網址都要帶 ?v=${scene.version}：Übersicht 會快取圖片，不帶的話換圖後會拿舊圖配新尺寸
const ASSETS = "claude-usage.widget/assets";
const MODEL_COLORS = ["#7fa6d9", "#d9772f", "#9bbf7a"];
const OTHER_COLOR = "#a99bc4";
const TREND_HEIGHT = 46;

const boxStyle = ([left, top, width, height]) => ({ left, top, width, height });

const Gauge = ({ percent, level, tick }) => (
  <div className="gauge">
    <i className={level} style={{ width: `${view.barPercent(percent)}%` }} />
    {typeof tick === "number" && <u style={{ left: `${view.barPercent(tick)}%` }} />}
  </div>
);

const Heading = ({ title, note }) => <h4><span>{title}</span><small>{note}</small></h4>;

const SkyBody = ({ tone, camera, elapsed }) => {
  const body = view.skyBody(tone, camera, elapsed);
  if (!body) return null;
  const { kind, size, point } = body;
  return <div className={kind} style={boxStyle([point[0] - size / 2, point[1] - size / 2, size, size])} />;
};

const Fire = ({ camera, level }) => {
  if (level === 0) return null;
  const [x, y, w, h] = camera.fire;
  return (
    <div className="fire" style={boxStyle([x, y, w, h])}>
      {[0, 1, 2, 3].map((frame) => <img key={frame} className={`flame f${frame}`} src={`${ASSETS}/fire-${level}-${frame}.webp?v=${scene.version}`} alt="" />)}
    </div>
  );
};

const Glow = ({ camera, level }) => {
  const [x, y, w, h] = camera.fire;
  const radius = w * (0.9 + level * 0.22);
  return <div className="glow" style={{ ...boxStyle([x + w / 2 - radius, y + h * 0.86 - radius * 0.7, radius * 2, radius * 1.4]), opacity: level * 0.09 }} />;
};

// 由 id 算出固定的起播位移：同動作的人不整齊劃一，重畫時也不會重新起播
const phase = (id) => [...String(id)].reduce((h, c) => Math.imul(h ^ c.charCodeAt(0), 16777619) >>> 0, 2166136261) % 2000;

const Scene = ({ party, live, session, tone }) => {
  const art = `${ASSETS}/${tone}`;
  const name = view.cameraFor(party.length);
  const camera = scene.cameras[name];
  const level = view.fireLevel(session && session.percent);
  const members = view.sceneMembers(party, scene, live);
  return (
    <div className={`scene tone-${tone}`} title={`營火＝本次 session 剩餘額度，${tone === "day" ? "太陽" : "月亮"}＝這段時間過了多少`}>
      <img className="layer" src={`${art}/sky-${name}.webp?v=${scene.version}`} alt="" />
      <SkyBody tone={tone} camera={camera} elapsed={session && session.elapsed_percent} />
      <img className="layer" src={`${art}/land-${name}.webp?v=${scene.version}`} alt="" />
      <Glow camera={camera} level={level} />
      {members.map((placed) => {
        const { member, job, action, box } = placed;
        const [x, y, w, h] = placed.art;
        const frames = Object.values(scene.actions[job]).reduce((sum, list) => sum + list.length, 0);
        return (
          <div className="member" key={member.id} style={boxStyle(box)}>
            <i />
            <div style={boxStyle([x - box[0], y - box[1], w, h])}>
              <img className={`act-${job}-${action}`} style={{ width: `${frames * 100}%`, animationDelay: `-${phase(member.id)}ms` }} src={`${art}/${placed.sprite}?v=${scene.version}`} alt="" />
            </div>
          </div>
        );
      })}
      <Fire camera={camera} level={level} />
    </div>
  );
};

const Limits = ({ limits, tools }) => {
  const { large, small } = view.limitRows(limits, tools);
  const now = Date.now();
  return (
  <div className={small.length > 0 ? "limits mixed" : "limits"}>
    {limits.length === 0 && <p className="hint">尚無額度資料</p>}
    {large.map((limit, index) => {
      const note = view.limitNote(limit);
      return (
        <div className="limit" key={index}>
          <div className="row"><span className="grow">{limit.label || "未知限制"}</span><span className="muted">{view.resetText(limit)}</span><b className="big">{view.hpText(limit.percent)}</b></div>
          <Gauge percent={limit.percent} level={view.limitLevel(limit)} tick={limit.elapsed_percent} />
          <div className={note.warn ? "note warn" : "note"}>{note.text}</div>
        </div>
      );
    })}
    {small.map((row, index) => {
      const note = view.smallNote(row, now);
      return (
        <div className={view.isOldNumber(row, now) ? "small old" : "small"} key={index} title={view.smallTitle(row, now)}>
          <span className="name">{row.label || "未知限制"}</span><Gauge percent={row.percent} level={view.limitLevel(row)} tick={row.elapsed_percent} /><b>{view.hpText(row.percent)}</b><span className={note.warn ? "note warn" : "note"}>{note.text}</span>
        </div>
      );
    })}
  </div>
  );
};

const Member = ({ member, index, compact, action }) => {
  const project = member.project || "未知專案";
  const activity = view.activityText(member, action, Date.now());
  const blocked = action === "blocked";
  const hp = view.hpText(member.hp);
  const host = member.host && <span className="host">{member.host}</span>;
  return (
    <div className={blocked ? "mem blocked" : "mem"} title={[project, member.host, activity, `HP ${hp}`].filter(Boolean).join("，")}>
      <img src={`${ASSETS}/head-${view.memberJob(member, index)}.webp?v=${scene.version}`} alt="" />
      <div className="grow">
        <div className="row"><b className="name">{project}</b>{!compact && host}{compact ? <b>{hp}</b> : <span className={blocked ? "need" : "muted"}>{activity}</span>}</div>
        <div className="row hp">{compact ? host : <span className="muted">HP</span>}<Gauge percent={member.hp} level={view.hpLow(member.hp) ? "warning" : "healthy"} />{!compact && <b className="hp-text">{hp}</b>}</div>
      </div>
    </div>
  );
};

const Party = ({ party, live, more, known }) => {
  const compact = view.partyColumns(party.length) === 2;
  return (
    <div>
      <Heading title="隊伍（HP＝剩餘 context）" note={more > 0 ? `還有 ${more} 位` : ""} />
      <div className={compact ? "party two" : "party"}>
        {party.length === 0 && <p className="hint">{known ? "營地裡還沒有人，開始對話就會有隊員報到" : "尚無隊伍資料"}</p>}
        {party.map((member, index) => <Member key={member.id} member={member} index={index} compact={compact} action={view.memberAction(member, live)} />)}
      </div>
    </div>
  );
};

const Cost = ({ cost, daily }) => {
  const models = view.topModels(cost.by_model).map((row, i) => ({ ...row, color: row.model === "other" ? OTHER_COLOR : MODEL_COLORS[i] }));
  const heights = view.trendHeights(daily, TREND_HEIGHT);
  return (
    <div>
      <Heading title="旅費（成本估算）" note="估算值，訂閱制不依此收費" />
      <div className="row total"><b>{view.formatUsd(cost.today_usd)}</b><span className="muted">今日，本週 {view.formatUsdShort(cost.week_usd)}</span></div>
      <div className="stack">{models.filter((row) => row.today_usd > 0).map((row) => <i key={row.model} style={{ flexGrow: row.today_usd, background: row.color }} />)}</div>
      <div className="models">
        {models.length === 0 && <p className="hint">{cost.week_usd == null ? "尚無成本資料" : "本週還沒有用量"}</p>}
        {models.map((row) => (
          <div className="row" key={row.model}><i className="dot" style={{ background: row.color }} /><span className="name">{row.label || row.model}</span><span className="muted">本週 {view.formatUsdShort(row.week_usd)}</span><b>{view.formatUsd(row.today_usd)}</b></div>
        ))}
      </div>
      <div className="trend">
        {daily.length === 0 && <p className="hint">尚無 7 天走勢</p>}
        {daily.map((day, i) => (
          <div key={day.date} className={i === daily.length - 1 ? "day today" : "day"} title={`${day.date}：${view.formatUsd(day.usd)}`}><i style={{ height: heights[i] }} /><span>{view.weekdayText(day.date)}</span></div>
        ))}
      </div>
    </div>
  );
};

const Quests = ({ projects, errors, known }) => (
  <div>
    <Heading title="委託（專案，今日）" />
    <div className="quests">
      {projects.length === 0 && <p className="hint">{known ? "今天還沒有委託" : "尚無專案資料"}</p>}
      {projects.slice(0, errors.length > 0 ? 3 : 5).map((project, index) => (
        <div className="row quest" key={index} title={`${project.name || "未知專案"}：${view.formatTokens(project.tokens || 0)} tokens`}>
          <span className="name">{project.name || "未知專案"}</span><Gauge percent={project.percent} level="normal" /><b>{view.hpText(project.percent)}</b>
        </div>
      ))}
      {errors.length > 0 && <div className="errors" title={errors.join("\n")}>{errors.length > 1 ? `（共 ${errors.length} 則）` : ""}{errors.join("；")}</div>}
    </div>
  </div>
);

const EffectsSwitch = ({ on, dispatch }) => {
  const toggle = (event) => {
    event.stopPropagation(); // 不要順便打開報表
    view.saveEffects(storage(), !on);
    dispatch({ type: "SET_EFFECTS", effects: !on });
  };
  return <button type="button" className="fx" aria-pressed={on} onClick={toggle} title={on ? "按一下關掉所有動畫，比較省電" : "按一下讓火焰和旅人動起來"}>特效：{on ? "全開" : "全關"}</button>;
};

const CARD = { width: WIDTH, height: CARD_HEIGHT };
const CORNER = view.resizeCorner(POSITION);
const fit = (scale) => view.fitScale(scale, CARD, POSITION, { width: window.innerWidth, height: window.innerHeight });

// 放在卡片外層：在卡片裡面的話，放開滑鼠會被當成點卡片而打開報表
const ResizeHandle = ({ scale, dispatch }) => {
  const start = (event) => {
    if (event.button !== 0) return;
    const handle = event.currentTarget;
    const { clientX, clientY, pointerId } = event;
    let current = scale;
    const move = (e) => {
      current = fit(view.dragScale(scale, e.clientX - clientX, e.clientY - clientY, CARD, POSITION));
      dispatch({ type: "SET_SCALE", scale: current });
    };
    const end = () => {
      handle.removeEventListener("pointermove", move);
      if (current !== scale) view.saveScale(storage(), current);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("lostpointercapture", end, { once: true });
    handle.setPointerCapture(pointerId);
  };
  return <div className={`resize resize-${Object.keys(CORNER).join("-")}`} style={CORNER} onPointerDown={start} title={`拉角落調整大小（目前 ${Math.round(scale * 100)}%）`} />;
};

export const render = ({ output, effects = true, scale: wanted = 1 }, dispatch) => {
  const scale = fit(wanted);
  const { state: text, live } = view.splitOutput(output);
  const parsed = view.parseState(text);
  // 沒有 state 檔也走同一個版面，外框才不會跳
  const state = view.normalizeState(parsed);
  const updated = parsed ? view.freshness(state.generated_at, Date.now()) : { stale: true, text: "尚無資料，collector 執行中…" };
  return (
    <div className="camp-frame" style={{ width: WIDTH * scale, height: CARD_HEIGHT * scale }}>
      <div className={effects ? "camp-card fx-on" : "camp-card"} style={{ transform: `scale(${scale})` }} onClick={() => run(OPEN_REPORT)}>
        <style>{style}</style>
        <Scene party={state.party} live={live} session={view.sessionLimit(state.limits)} tone={view.toneFor(new Date())} />
        <div className="body">
          <Limits limits={state.limits} tools={state.tools} />
          <Party party={state.party} live={live} more={state.party_more} known={Boolean(parsed && parsed.party)} />
          <Cost cost={state.cost} daily={state.daily} />
          <Quests projects={state.projects} errors={state.errors.map(String)} known={Boolean(parsed && parsed.projects)} />
          <EffectsSwitch on={effects} dispatch={dispatch} />
          <div className={updated.stale ? "updated stale" : "updated"}>{updated.text}</div>
        </div>
      </div>
      <ResizeHandle scale={scale} dispatch={dispatch} />
    </div>
  );
};

export const className = { ...POSITION };

export const style = `
  .camp-frame { position: relative; } .camp-card { transform-origin: 0 0; }
  .resize { position: absolute; width: 18px; height: 18px; cursor: nwse-resize; -webkit-user-select: none; user-select: none; } .resize-top-right, .resize-bottom-left { cursor: nesw-resize; }
  .resize::before { content: ""; position: absolute; inset: 2px; opacity: .85; background: repeating-linear-gradient(135deg, transparent 0 2px, #e3c67e 2px 3.5px); clip-path: polygon(0 0, 100% 0, 0 100%); }
  .resize-bottom-right::before { transform: rotate(180deg); } .resize-top-right::before { transform: scaleX(-1); } .resize-bottom-left::before { transform: scaleY(-1); }
  .resize:hover::before { opacity: 1; }
  /* 拖拉時讓把手蓋滿螢幕：Übersicht 一發現滑鼠離開 widget 就會停收滑鼠事件，往外拉會斷掉 */
  .resize:active::after { content: ""; position: fixed; top: 0; right: 0; bottom: 0; left: 0; }

  .camp-card, .camp-card * { box-sizing: border-box; margin: 0; }
  .camp-card { width: ${WIDTH}px; height: ${CARD_HEIGHT}px; overflow: hidden; background: #0e1426; color: #e8dcc0; font: 12px/18px -apple-system, "PingFang TC", sans-serif; font-variant-numeric: tabular-nums; box-shadow: 0 0 0 1px #0e1426, 0 0 0 3px #c9a961, 0 16px 40px rgba(0,0,0,.47); }
  .camp-card b { font-weight: 600; } .camp-card .muted { color: #b8ad93; white-space: nowrap; }
  .camp-card .row { display: flex; align-items: baseline; gap: 8px; } .camp-card .grow, .camp-card .name { flex: 1; min-width: 0; }
  .camp-card .name { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; } .camp-card .hint { color: #b8ad93; }

  .scene { position: relative; width: 372px; height: 204px; overflow: hidden; background: #241f4a; }
  .scene > *, .fire img, .member > * { position: absolute; } .scene .layer { left: 0; top: 0; width: 372px; height: 204px; }
  .moon { border-radius: 50%; background: radial-gradient(circle at 42% 40%, #f8f4e4 0 45%, #e6dfc8 100%); }
  .sun { border-radius: 50%; background: radial-gradient(circle, #fffdf0 0 38%, #ffe9a0 70%, #ffd35e 100%); box-shadow: 0 0 26px 10px rgba(255,226,130,.65), 0 0 70px 30px rgba(255,236,170,.35); }
  .tone-midnight .moon { background: radial-gradient(circle at 42% 40%, #dfe6f5 0 45%, #b9c4de 100%); } .tone-day .glow { display: none; }
  .glow { background: radial-gradient(closest-side, #ffb163, rgba(255,140,60,.45) 45%, rgba(255,120,40,0)); }
  .member img, .fire img { left: 0; top: 0; width: 100%; height: 100%; }
  .member div { overflow: hidden; }
  .member i { left: 16%; top: 90%; width: 68%; height: 10%; background: radial-gradient(closest-side, rgba(8,6,18,.62), rgba(8,6,18,.3) 55%, rgba(8,6,18,0)); }
  .flame { opacity: 0; } .flame.f0 { opacity: 1; }
  .fx-on .flame { animation: camp-flame 1s step-end infinite; } .flame.f0 { animation-delay: -1s; } .flame.f1 { animation-delay: -.75s; } .flame.f2 { animation-delay: -.5s; } .flame.f3 { animation-delay: -.25s; }
  @keyframes camp-flame { 0% { opacity: 1; } 25%, 100% { opacity: 0; } }
  ${view.actionCss(scene.actions)}
  @media (prefers-reduced-motion: reduce) { .fx-on .flame, .fx-on .member img { animation: none !important; } }

  .camp-card .body { position: relative; height: ${CARD_HEIGHT - 204}px; padding: 14px 18px 0; }
  .camp-card h4 { display: flex; align-items: baseline; justify-content: space-between; height: 36px; padding-top: 13px; font-size: 13px; line-height: 19px; font-weight: 600; color: #e3c67e; }
  .camp-card h4 small { font-size: 11px; font-weight: 400; color: #b8ad93; }
  .gauge { flex: 1; position: relative; height: 10px; padding: 2px; background: #0a0f1e; box-shadow: 0 0 0 1px rgba(201,169,97,.4); }
  .gauge i { display: block; height: 6px; background: #c9a961; } .gauge i.healthy { background: #9bbf7a; } .gauge i.warning { background: #d9772f; } .gauge i.critical { background: #dd5144; }
  .gauge u { position: absolute; top: -3px; bottom: -3px; width: 2px; margin-left: -1px; background: #e8dcc0; }

  .limits { display: flex; flex-direction: column; justify-content: space-around; height: 168px; } .limit { height: 56px; }
  .limit .row { height: 20px; line-height: 20px; margin-bottom: 3px; } .limit .grow { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; } .limit .big { font-size: 15px; }
  .limit .note { height: 16px; margin-top: 2px; line-height: 16px; font-size: 11px; color: #b8ad93; white-space: nowrap; } .limit .note.warn { font-size: 12px; font-weight: 600; color: #f0934f; }

  .limits.mixed { justify-content: flex-start; } .mixed .limit { height: 54px; }
  .small { display: flex; align-items: center; gap: 8px; height: 20px; } .small .name { flex: 0 0 72px; } .small b { width: 34px; text-align: right; }
  .small .note { flex: 0 0 104px; font-size: 11px; text-align: right; color: #b8ad93; white-space: nowrap; } .small .note.warn { font-weight: 600; color: #f0934f; }
  .small.old b, .small.old .gauge, .small.old .note:not(.warn) { opacity: .6; }

  .party { height: 204px; } .party.two { display: grid; grid-template-columns: 165px 165px; grid-auto-rows: 48px; gap: 4px 6px; }
  .mem { display: flex; align-items: center; gap: 9px; height: 48px; margin-bottom: 4px !important; padding: 3px 8px; border: 1px solid rgba(201,169,97,.4); background: #171f38; }
  .party.two .mem { gap: 7px; margin: 0 !important; padding: 3px 6px; } .mem > img { flex: none; width: 38px; height: 38px; border-radius: 2px; } .party.two .mem > img { width: 34px; height: 34px; }
  .mem.blocked { border-color: #d9772f; } .mem .need { font-weight: 700; color: #f0934f; white-space: nowrap; }
  .mem .row.hp { align-items: center; } .mem .hp-text { min-width: 32px; text-align: right; }
  .mem .host { flex: none; max-width: 90px; padding: 0 5px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-size: 10px; line-height: 14px; color: #cfe0f5; background: #2c3f66; border-radius: 2px; } .party.two .host { max-width: 48px; }

  .total { height: 30px; } .total b { font-size: 28px; line-height: 30px; }
  .stack { display: flex; gap: 2px; height: 10px; margin: 8px 0 7px !important; background: #0a0f1e; } .stack i { flex: 0 0 0; min-width: 2px; }
  .models { height: 54px; } .models .dot { flex: none; width: 8px; height: 8px; margin-right: -2px; }
  .trend { display: flex; height: 74px; padding-top: 10px; } .day { display: flex; flex: 0 0 48px; flex-direction: column; align-items: center; justify-content: flex-end; }
  .day i { width: 36px; background: #7e7049; } .day.today i { background: #d9772f; } .day span { height: 18px; padding-top: 1px; font-size: 11px; line-height: 17px; color: #b8ad93; } .day.today span { color: #e8dcc0; }

  .quests { height: 100px; } .quest { align-items: center !important; height: 20px; } .quest .name { flex: 0 0 84px; } .quest b { width: 34px; text-align: right; }
  .errors { display: -webkit-box; height: 36px; margin-top: 2px !important; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow-wrap: anywhere; font-size: 11px; color: #ff9d8a; }
  .fx { position: absolute; left: 18px; bottom: 7px; height: 18px; padding: 0 6px; border: 1px solid rgba(201,169,97,.4); border-radius: 2px; background: #171f38; color: #e8dcc0; font: 11px/16px -apple-system, "PingFang TC", sans-serif; cursor: pointer; }
  .fx:hover { border-color: #c9a961; } .fx:focus-visible { outline: 2px solid #c9a961; }
  .updated { position: absolute; left: 96px; right: 18px; bottom: 7px; height: 18px; font-size: 11px; text-align: right; color: #b8ad93; }
  .updated.stale { padding: 0 6px; text-align: center; font-weight: 600; color: #0e1426; background: #f0934f; }
`;
