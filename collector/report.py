"""報表頁「夜晚小鎮」：一扇窗一天、一棟樓一週，共 13 週。

輸出是自足的單一 HTML（圖用 data URI、不外連）。
輸出不含產生時間：呼叫端靠「內容沒變就不重寫檔案」。
"""
import base64
import html
import json
import math
from datetime import date, timedelta
from pathlib import Path

from collector import history, pricing

WEEKS = 13
RECENT_DAYS = 30
TOP_PROJECTS = 5
STAGE_W, STAGE_H = 1000, 420
# 亮度 0～4 級的燈色不透明度（照核可樣稿）。用背景色的 alpha 而不是元素 opacity，選取白框才不會跟著變淡。
ALPHA = (0.12, 0.34, 0.56, 0.78, 1)
WEEKDAYS = "一二三四五六日"


def _clean_days(days, today):
    """只留日期與結構都正常、且不在未來的日子；帳本是磁碟上的檔，怪資料不能讓整頁出不來。"""
    out = {}
    for key, entry in (days or {}).items():
        try:
            day = date.fromisoformat(key)
        except (TypeError, ValueError):
            continue
        if day > today or not isinstance(entry, dict) or not isinstance(entry.get("by_model"), dict):
            continue
        out[day] = entry
    return out


def _day_costs(by_model, table):
    """回傳 (當天總額, [(顯示名, 金額)] 由大到小, 沒有價格的模型)。"""
    usage = {m: history._clean_usage(u) for m, u in by_model.items() if isinstance(u, dict)}
    per_model, _ = pricing.estimate_cost_by_model(usage, table)
    models = table.get("models", {})
    merged = {}
    for key in sorted(per_model):
        base = key.split("#")[0]
        name = models.get(base, {}).get("display") or base
        merged[name] = merged.get(name, 0.0) + per_model[key]
    unpriced = {m.split("#")[0] for m, u in usage.items() if m not in per_model and any(u.values())}
    ordered = sorted(merged.items(), key=lambda kv: (-kv[1], kv[0]))
    return sum(v for _, v in ordered), ordered, unpriced


def _money(usd):
    return f"${usd:,.0f}" if usd >= 100 else f"${usd:,.2f}"


def _date_text(day):
    return f"{day.month} 月 {day.day} 日"


def _level(usd, peak):
    if usd <= 0:
        return 0
    # 減一個極小值：剛好 75% 不能因為浮點誤差進到下一級
    return min(4, max(1, math.ceil(usd * 4 / peak - 1e-9)))


def _scene(assets_dir):
    """回傳 (各週各日的窗中心, 窗尺寸)。"""
    try:
        town = json.loads((assets_dir / "scene.json").read_text(encoding="utf-8"))["town"]
        weeks = [[(float(x), float(y)) for x, y in week] for week in town["weeks"]]
        width, height = (float(v) for v in town["window"])
        if len(weeks) == WEEKS and all(len(week) == 7 for week in weeks):
            return weeks, (width, height)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    # 美術檔壞掉時仍要能點每一天，退回單純的格子
    return ([[(1000 * (w + 1) / 14, 150.0 + 35 * d) for d in range(7)] for w in range(WEEKS)],
            (27.0, 20.0))


def _town_image(assets_dir):
    try:
        raw = (assets_dir / "town.webp").read_bytes()
    except OSError:
        return ""
    return ('<img alt="" src="data:image/webp;base64,'
            f'{base64.b64encode(raw).decode("ascii")}">')


def _project_rows(recent):
    totals = {}
    for entry in recent:
        projects = entry.get("projects")
        if not isinstance(projects, dict):
            continue
        for name, tokens in projects.items():
            if isinstance(tokens, (int, float)) and not isinstance(tokens, bool) and tokens > 0:
                totals[name] = totals.get(name, 0) + tokens
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    rows = ranked[:TOP_PROJECTS]
    rest = sum(v for _, v in ranked[TOP_PROJECTS:])
    if rest:
        rows.append(("其他", rest))
    if not rows:
        return '<p class="m">近 30 天沒有專案紀錄</p>'
    total, widest = sum(totals.values()), max(v for _, v in rows)
    return "".join(
        f'<div class="r"><span title="{html.escape(str(name))}">{html.escape(str(name))}</span>'
        f'<div class="b"><i style="width:{value / widest * 100:.1f}%"></i></div>'
        f'<b>{value / total * 100:.1f}%</b></div>'
        for name, value in rows)


def render_html(days, table, today, assets_dir):
    assets_dir = Path(assets_dir)
    ledger = _clean_days(days, today)
    monday = today - timedelta(days=today.weekday())
    first = monday - timedelta(weeks=WEEKS - 1)
    shown = [first + timedelta(days=i) for i in range((today - first).days + 1)]
    recent_start = today - timedelta(days=RECENT_DAYS - 1)

    costs, unpriced = {}, set()
    for day in sorted(ledger):
        if day >= first or day >= recent_start:
            usd, models, unknown = _day_costs(ledger[day]["by_model"], table)
            costs[day] = (usd, models)
            unpriced |= unknown
    usd_of = {day: cost[0] for day, cost in costs.items()}

    recent = [d for d in sorted(costs) if d >= recent_start]
    total = sum(usd_of[d] for d in recent)
    # 帳本剛開始記的時候，除以 30 會把平均壓得很低
    span = min(RECENT_DAYS, (today - min(ledger)).days + 1) if ledger else 0
    average = total / span if span else 0.0
    best = max(recent, key=lambda d: usd_of[d], default=None)
    best_text = (f"{_date_text(best)}，{_money(usd_of[best])}"
                 if best is not None and usd_of[best] > 0 else "—")

    in_view = [d for d in shown if d in costs]
    selected = today if today in costs else max(in_view, default=today)
    peak = max((usd_of[d] for d in in_view), default=0.0)

    weeks, (win_w, win_h) = _scene(assets_dir)
    windows = []
    for index, day in enumerate(shown):
        x, y = weeks[index // 7][index % 7]
        usd = usd_of.get(day, 0.0)
        level = _level(usd, peak)
        label = f"{_date_text(day)}，星期{WEEKDAYS[day.weekday()]}"
        tip = f"{label}，{_money(usd)}"
        chosen = day == selected
        windows.append(
            f'<button type="button" class="w{" sel" if chosen else ""}" data-date="{day.isoformat()}" '
            f'data-level="{level}" data-label="{label}" title="{tip}" aria-label="{tip}" '
            f'aria-pressed="{"true" if chosen else "false"}" '
            f'style="left:{x - win_w / 2:.1f}px;top:{y - win_h / 2:.1f}px;'
            f'width:{win_w:g}px;height:{win_h:g}px;background:rgba(255,200,97,{ALPHA[level]});'
            f'box-shadow:0 0 {level * 5}px {level}px rgba(255,176,68,0.53)"></button>')

    labels = []
    for week in range(WEEKS):
        start = first + timedelta(weeks=week)
        if week == 0 or start.month != (start - timedelta(weeks=1)).month:
            labels.append((week, start.month))
    # 最左邊只剩一週的月份，標籤會和下個月疊在一起
    if len(labels) > 1 and labels[1][0] - labels[0][0] < 2:
        labels.pop(0)
    month_html = "".join(
        f'<span style="left:{weeks[week][0][0] / STAGE_W * 100:.2f}%">{month} 月</span>'
        for week, month in labels)

    data = {
        d.isoformat(): {"usd": round(usd_of[d], 6),
                        "models": [[name, round(v, 6)] for name, v in costs[d][1]]}
        for d in in_view
    }
    # 「<」整個改成跳脫序列：名稱裡的 </script> 或 <!-- 都出不了資料區
    data_json = json.dumps(data, ensure_ascii=False, sort_keys=True).replace("<", "\\u003c")

    notes = []
    if not ledger:
        notes.append("尚無歷史資料")
    if unpriced:
        names = "、".join(html.escape(str(n)) for n in sorted(unpriced))
        notes.append(f"以下模型沒有價格資料，未計入金額：{names}")
    note_html = "".join(f'<p class="note">{n}</p>' for n in notes)
    legend = "".join(f'<i style="opacity:{a}"></i>' for a in ALPHA)

    return (
        '<!DOCTYPE html>\n<html lang="zh-Hant">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        f"<title>Waycamp 用量紀錄</title>\n<style>{_CSS}</style>\n</head>\n<body>\n<main>\n"
        "<h1>Waycamp 用量紀錄</h1>\n"
        '<p class="m">一扇窗是一天，一棟樓是一週。燈越亮，那天用得越多。金額為估算值。</p>\n'
        '<div class="k">'
        f'<div><span class="m">近 30 天（成本估算）</span><b id="kpi-30d">{_money(total)}</b></div>'
        f'<div><span class="m">平均每天</span><b id="kpi-avg">{_money(average)}</b></div>'
        f'<div><span class="m">近 30 天用最多的一天</span><b id="kpi-max">{best_text}</b></div>'
        "</div>\n"
        f"{note_html}\n"
        f'<div class="town" id="town"><div class="stage" id="stage">{_town_image(assets_dir)}'
        f'{"".join(windows)}</div></div>\n'
        f'<div class="mo m">{month_html}</div>\n'
        f'<div class="lg m">少{legend}多</div>\n'
        '<div class="c">'
        '<section><h2 id="day-title">當天明細</h2><div id="detail"></div></section>'
        '<section><h2>近 30 天的專案（token 占比）</h2>'
        f'<div id="projects">{_project_rows([ledger[d] for d in recent])}</div></section>'
        "</div>\n</main>\n"
        f'<script type="application/json" id="data">{data_json}</script>\n'
        f"<script>{_JS}</script>\n</body>\n</html>\n"
    )


_CSS = """
*{box-sizing:border-box;margin:0}
body{background:#0b1020;color:#e8dcc0;font:14px/1.5 -apple-system,"PingFang TC",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1040px;margin:0 auto;padding:32px 20px 40px}
h1{font-size:24px}h2{font-size:16px;color:#e3c67e;margin-bottom:10px}
.m{color:#b8ad93}.note{color:#e3c67e;margin:0 0 14px}
.k{display:flex;flex-wrap:wrap;gap:12px 40px;margin:18px 0 20px}.k b{font-size:28px;display:block;line-height:1.2}
.town{max-width:1000px;height:420px;overflow-x:auto;overflow-y:hidden;background:#2c2f6b;box-shadow:0 0 0 1px #0b1020,0 0 0 3px #c9a961}
.stage{position:relative;width:1000px;height:420px;transform-origin:0 0}.stage img{width:100%;height:100%;display:block}
.w{position:absolute;border:0;padding:0;border-radius:0;cursor:pointer;appearance:none;-webkit-appearance:none}
.w:focus-visible{outline:2px dashed #e3c67e;outline-offset:3px}.w.sel{outline:2px solid #fff;outline-offset:3px}
.mo{position:relative;max-width:1000px;height:28px;margin-top:8px}.mo span{position:absolute;transform:translateX(-50%);white-space:nowrap}
.lg{display:flex;align-items:center;gap:6px;justify-content:flex-end;max-width:1000px}.lg i{width:18px;height:13px;background:#ffc861}
.c{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:40px;margin-top:28px;max-width:1000px}
.r{display:flex;align-items:center;gap:12px;margin:8px 0}
.r>span:first-child{width:104px;flex:none;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.b{flex:1;height:10px;background:#1a223c}.b i{display:block;height:100%;background:#c9a961}
.r b{min-width:64px;text-align:right}
@media (max-width:760px){.c{grid-template-columns:minmax(0,1fr);gap:24px}}
"""

_JS = """
(function () {
  var data = JSON.parse(document.getElementById("data").textContent);
  var windows = document.querySelectorAll(".w");
  var title = document.getElementById("day-title");
  var detail = document.getElementById("detail");
  function money(v) {
    var digits = v >= 100 ? 0 : 2;
    return "$" + v.toLocaleString("en-US", {minimumFractionDigits: digits, maximumFractionDigits: digits});
  }
  function add(parent, tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = text;
    parent.appendChild(el);
    return el;
  }
  function show(button) {
    windows.forEach(function (w) {
      w.classList.toggle("sel", w === button);
      w.setAttribute("aria-pressed", w === button ? "true" : "false");
    });
    var day = data[button.getAttribute("data-date")];
    title.textContent = button.getAttribute("data-label");
    detail.textContent = "";
    if (!day || !day.models.length) {
      add(detail, "p", "m", day ? "這天沒有可計價的用量" : "這天沒有用量");
      return;
    }
    var top = day.models[0][1];
    day.models.forEach(function (model) {
      var row = add(detail, "div", "r");
      add(row, "span", "", model[0]).title = model[0];
      add(add(row, "div", "b"), "i").style.width = (top > 0 ? model[1] / top * 100 : 0) + "%";
      add(row, "b", "", money(model[1]));
    });
  }
  windows.forEach(function (w) {
    w.addEventListener("click", function () { show(w); });
  });
  var chosen = document.querySelector(".w.sel");
  if (chosen) show(chosen);

  var town = document.getElementById("town");
  var stage = document.getElementById("stage");
  // 整座小鎮等比縮放，窗戶和底圖才不會錯位，窄視窗也看得到本週
  function fit() {
    var k = Math.min(1, town.clientWidth / 1000);
    stage.style.transform = "scale(" + k + ")";
    town.style.height = 420 * k + "px";
    town.style.overflow = "hidden";
  }
  window.addEventListener("resize", fit);
  fit();
})();
"""
