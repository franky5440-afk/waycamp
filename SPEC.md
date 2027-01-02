# SPEC — Waycamp（桌面 Claude 用量 Widget）

版本 0.1（2026-09-08 建立）。本檔是**唯一規格權威**；實作行為規則見 `AGENTS.md`，
專案脈絡見 `CLAUDE.md`。三份檔不重複同一件事。

---

## 1. 目標

在 Cinnamon 桌面上常駐一個 desklet，隨時看得到 Claude 用量，不必開瀏覽器或打指令。

必須同時呈現三類資訊（Frank 2026-09-08 拍板，三者皆為必要，非二選一）：

| # | 區塊 | 內容 | 資料來源 |
|---|---|---|---|
| A | **額度**（主視覺） | 5 小時 session %、每週 %、分模型週限 %，各自的重置時間 | Usage API |
| B | **成本估算** | 今日 / 本週的 token 換算美金 | 逐字稿 + 價格表 |
| C | **專案排行** | 各專案今日 token 佔比（Top 5） | 逐字稿 |

---

## 2. 資料來源（皆已實測，Evidence 層）

### 2.1 來源 A：Usage API（額度百分比）

```
GET https://api.anthropic.com/api/oauth/usage
Authorization: Bearer <claudeAiOauth.accessToken>
anthropic-beta: oauth-2025-04-20
```

Token 取自 `~/.claude/.credentials.json` 的 `claudeAiOauth.accessToken`。
2026-09-08 實測 HTTP 200，回傳與 claude.ai Settings→Usage 畫面一致。

**只讀 `limits` 陣列，不要硬編模型名。** 每個元素長這樣：

```json
{
  "kind": "session | weekly_all | weekly_scoped",
  "group": "session | weekly",
  "percent": 34,
  "severity": "normal",
  "resets_at": "2026-09-11T17:00:00+00:00",
  "scope": { "model": { "display_name": "Fable" }, "surface": null },
  "is_active": true
}
```

顯示規則：
- 標題文字＝`scope.model.display_name` 有值就用它，否則依 `kind` 對應
  （`session`→「本次 session」、`weekly_all`→「本週全部模型」）。
- **未來多出新的 limit 條目要能自動顯示**，不得因為程式沒認得就整條吞掉。
- `resets_at` 是 UTC，**顯示一律換算台灣時間（UTC+8）**，格式如「4 小時 46 分後重置」。

頂層還有 `five_hour` / `seven_day` 等欄位，與 `limits` 重複，**只當 `limits` 缺漏時的
fallback**，不平行維護兩套邏輯。

### 2.2 來源 B：逐字稿（token 實算）

`~/.claude/projects/<專案目錄名>/**/*.jsonl`，每行一個 JSON。
`type == "assistant"` 的行有 `message.model` 與 `message.usage`：

```json
{"input_tokens":2,"cache_creation_input_tokens":42032,
 "cache_read_input_tokens":29800,"output_tokens":489,
 "output_tokens_details":{"thinking_tokens":184}}
```

專案名＝目錄名反解（`-home-lintzuyang-Claude-quantum` → `quantum`）。
時間戳用該行的 `timestamp`（UTC），分日一律按**台灣時間**切。

⚠️ **不要用 `~/.claude/stats-cache.json`。** 它停在 2026-08-12 就沒再更新，是死資料。

---

## 3. 🔴 硬性效能約束

本機是 **2012 iMac (i5)**，且逐字稿現況 **335 檔 / 254 MB 且持續長大**。

- **禁止每次更新都全量掃描。** 必須做增量：記住每個檔的 `(size, mtime)`，
  只讀「變大的檔案從上次 offset 之後的部分」，其餘直接跳過。
- 快取放 `~/.cache/claude-usage-widget/`，不寫進專案目錄、不寫進 `~/.claude`。
- **絕不在 desklet 的 GJS 主執行緒解析 jsonl** —— 會直接凍住整個桌面。

---

## 4. 架構：兩層，用一個 JSON 檔接起來

```
collector/（Python 3，背景執行）
   └─ 讀 API + 增量掃逐字稿 → 寫 state.json
                    ↓
desklet/（cjs/GJS，只讀 state.json 畫圖）
```

分層理由：GJS 適合畫 UI、不適合啃 254MB 檔案；Python 適合啃檔案、不該碰 UI。
接縫只有一個檔，兩邊可獨立測試與替換。

### 4.1 介面契約（**先定死，實作不得更動**）

collector 輸出 `~/.cache/claude-usage-widget/state.json`，schema：

```json
{
  "schema_version": 1,
  "generated_at": "2026-09-08T21:55:00+08:00",
  "ok": true,
  "errors": [],

  "limits": [
    { "label": "本次 session", "percent": 3, "severity": "normal",
      "resets_at": "2026-09-09T02:40:00+08:00", "resets_in_text": "4 小時 46 分後" }
  ],

  "cost": {
    "today_usd": 12.34,
    "week_usd": 78.90,
    "pricing_version": "2026-09-08",
    "by_model": [
      { "model": "claude-opus-5", "label": "Opus 5",
        "today_usd": 8.20, "week_usd": 51.30 }
    ]
  },

  "projects": [
    { "name": "quantum", "tokens": 1234567, "percent": 42.1 }
  ],

  "totals": {
    "today_tokens": 2934567,
    "today_by_model": {
      "claude-opus-5": { "input_tokens": 120, "output_tokens": 45000,
                         "cache_creation_input_tokens": 300000,
                         "cache_creation_1h_input_tokens": 600000,
                         "cache_read_input_tokens": 1954880 }
    }
  }
}
```

規則：
- **`today_by_model` 的值是「分項 usage dict」不是單一數字**——成本估算要分別套用
  input / output / cache 寫入 / cache 讀取四種單價，只有總數算不出金額。
- **cache 寫入拆成不重疊的兩塊**（Frank 2026-09-23）：`cache_creation_1h_input_tokens` 是 1 小時 cache 寫入，
  `cache_creation_input_tokens` 是**扣掉 1h 之後**的部分（5 分鐘）。兩者相加＝逐字稿的總寫入，
  所以把 dict 的值全部加總仍是正確的 token 總數。來源是逐字稿 `usage.cache_creation.ephemeral_1h_input_tokens`；
  沒有這個明細的舊資料一律算 5 分鐘。
  ⚠️ 歷史帳本升版重建時只能重算逐字稿還在的日子；逐字稿已刪除的舊日子保留舊帳本數字，
  1h 寫入仍以 5 分鐘價計，那幾天的成本偏低。原始資料已不存在，無法補正（2026-09-23）。
- **所有時間欄位一律已經是台灣時間（UTC+8）的 ISO 字串**，desklet 不做時區換算。
- **`ok: false` 時其餘欄位仍須存在**（可為空陣列 / null），desklet 不得因缺欄位而炸掉。
- `errors` 是人看得懂的中文字串陣列，會直接顯示在 widget 上。

### 4.2 失敗必須是「可讀的降級」，不是空白

| 狀況 | 行為 |
|---|---|
| API 401 / token 過期 | `ok:false`、errors 加「登入已過期，請在終端機執行一次 claude」。**B、C 區塊照常顯示**（不依賴 API） |
| 沒有網路 | 同上，額度區塊顯示上次成功的數值並標「(舊資料)」 |
| `.credentials.json` 讀不到 | 同上，訊息換成「找不到憑證檔」 |
| 逐字稿目錄不存在 | 額度照常，B/C 顯示「—」 |

---

## 5. 🔒 安全約束（不可協商）

1. **憑證只讀，絕不寫入。** collector **不得**嘗試 refresh token、不得改寫
   `~/.claude/.credentials.json`。token 過期就降級顯示，由 Frank 自己跑一次 `claude` 續期。
   （理由：跟 CLI 搶著寫憑證檔會把登入狀態弄壞。）
2. **token 絕不出現在 log、stdout、state.json、錯誤訊息、commit 裡。** 任何一處出現即為缺陷。
3. `state.json` 權限設 `0600`。
4. **只打 `api.anthropic.com` 這一個網域**，不得有其他對外連線、不得有遙測。
   例外（§15）：可以執行使用者已安裝的 `agy` 查詢額度，連線由 `agy` 自己處理；本程式不碰它的憑證。
5. `.gitignore` 必須擋掉快取與任何 `*.credentials*`。

---

## 6. 成本估算（B 區塊）

價格表獨立成 `collector/pricing.json`，欄位含 `input` / `output` /
`cache_write` / `cache_write_1h` / `cache_read` 的每百萬 token 單價與 `version` 日期。
`cache_write` 是 5 分鐘 cache 寫入價（input × 1.25），`cache_write_1h` 是 1 小時 cache 寫入價（input × 2）。

- 程式**不得把價格寫死在 .py 裡**，一律讀 JSON。
- 找不到某個模型的價格 → 該模型不計入，並在 `errors` 加一條「模型 X 無價格資料」，
  **不得靜默當 0**（靜默當 0 會讓金額看起來很漂亮但是錯的）。
- ⚠️ 顯示時要標明這是**參考估算值**：Max 訂閱制下實際不會照這個金額收費。

### 6.1 分模型明細（`cost.by_model`）

只有總額看不出錢花在哪個模型上，所以總額之外還要給分項。

- 陣列，**依 `week_usd` 由大到小排序**，花最多的排最前面。
- **只列有用量的模型**（所有分項全為 0 的跳過，與 §6 的錯誤訊息規則一致）。
- 查不到價格的模型**不進這個陣列**（沒有金額可放），但 §6 的錯誤訊息照舊要有——
  使用者從錯誤訊息知道為什麼它沒出現，不是被無聲吞掉。
- `label` 是給人看的短名稱，**存在 `pricing.json` 每個模型的 `display` 欄位**，
  不在程式裡寫死對照表，也不從 model id 硬拼（`claude-fable-5-1` 拼不出「Fable 5.1」）。
- 🔴 **成本算法只能有一套。** 分項與總額必須來自同一個計算函式，
  不得為了分項另寫一份乘法——兩份遲早會對不起來，而且對不起來時沒人看得出是哪邊錯。

⚠️ **`pricing.json` 的 `version` 欄位在價格表內容變動時必須跟著更新**，
它會顯示在 widget 上；表變了版本沒變等於騙人。

---

## 7. 更新頻率

- API：每 **5 分鐘**。⚠️ **這不是禮貌問題，是硬限制**——2026-09-08 實際被
  Anthropic 回 `429 Too Many Requests`，額度區塊整塊變空白。
  原因是 desklet 每 30 秒更新一次、每次都叫 collector、collector 每次都打 API。
  ⇒ **節流必須做在 collector 裡**（`fetch_usage_throttled`），不能指望呼叫端自律：
  desklet 的更新間隔是使用者可調的，最短 10 秒。
  被回 429 之後改用 **15 分鐘** 的退避間隔，且**沿用上次成功的資料繼續顯示**
  （標明是舊資料），不要變成空白。相關契約由 tests 中「API 節流」那三條守著。
- 逐字稿增量掃描：每 **60 秒**。
- desklet 讀 `state.json`：每 **30 秒**，用 `GLib.spawn_async` 非同步呼叫 collector，
  **不得用同步呼叫**（會凍桌面）。

---

## 8. Desklet 規格

- 安裝路徑 `~/.local/share/cinnamon/desklets/claude-usage@lintzuyang/`
- 環境：Cinnamon **6.6.9**、直譯器 `cjs`（GJS）
- 必要檔：`metadata.json`、`desklet.js`、`settings-schema.json`、`stylesheet.css`
- 可設定項（settings-schema）：更新間隔、是否顯示成本、是否顯示專案排行、寬度
- UI：額度用橫條進度條（對應截圖那三條），成本與排行用文字列
- 深淺色主題都要能看（用 Cinnamon 主題色，不要寫死背景色）

---

## 9. 驗收標準

1. `python3 collector/main.py` 跑得完，產出的 `state.json` **完全符合 §4.1 schema**。
2. 測試全綠：`python3 -m pytest tests/ -v`。
3. 斷網 / 假造壞 token 兩種情境下，collector 仍 exit 0 且產出合法 `state.json`（`ok:false`）。
4. 第二次執行明顯比第一次快（證明增量掃描真的有生效，不是每次全掃）。
5. desklet 加到桌面後不當機，數字與 `claude.ai → Settings → Usage` 一致。
6. `grep -rE "sk-|accessToken|Bearer [A-Za-z0-9]" --include=*.py --include=*.js --include=*.json .`
   在 repo 內查無憑證值。

---

## 10. D 區塊：單一 session 的 context 佔用（2026-09-13 追加）

回答「我現在這個對話用掉多少 context」，與 A 區塊的**額度百分比意義完全不同**：
額度是計費窗口的消耗，context 是這一輪送進模型的對話長度，會因 compaction 下降。
**兩者不可互相換算、不可共用欄位。**

### 11.1 資料來源（2026-09-13 實測，Observation 層）

同樣讀 `~/.claude/projects/**/*.jsonl`，但**不走增量掃描那條路**——
增量掃描累加全部歷史，這裡要的是「最後一則的當下值」。

- **分子**：最後一則 `type=="assistant"` 且 `isSidechain != true` 的
  `message.usage` 之 `input_tokens + cache_read_input_tokens + cache_creation_input_tokens`。
  **`output_tokens` 不算**（下一輪才進 context）。
- **分母**：最後一則 `type=="attachment"` 且 `attachment.type=="model"` 的
  `attachment.identity.modelId`。含 `[1m]` → 1,000,000；開頭是 `claude-fable-5`（含 5.1）、`claude-opus-5`、`claude-haiku-5`、`claude-sonnet-5`（皆含 5.5）、`claude-opus-4-8`／`4-7`／`4-6` 或 `claude-sonnet-4-6`（`claude-sonnet-5` 起這幾項 2026-10-08 依官方模型表補）→ 1,000,000（原生 1M、不帶標記，Frank 2026-09-17）；否則 → 200,000。
- 大檔只讀頭尾各 256KB；**頭尾都沒有 model 宣告時才補掃中間段**（只篩 model 宣告行、取最後一筆），
  頭尾有就以頭尾為準，中間不得蓋掉檔尾（2026-10-08，Mac 實機 2.4MB session 的唯一 attachment 落在 byte 276,919）。Dispatch 的 system 行同一套。
- 🔴 **查不到 modelId 時 `context_window` 與 `percent` 一律 `null`，不得預設 200,000。**
  實測預設 20 萬會讓 1M 的 session 算出 116.5% 這種鬼數字，比留白更糟。

### 11.2 顯示規則（Frank 2026-09-13 拍板：方案 B）

顯示**最近 5 分鐘內有活動**的 session，依活動時間由新到舊，**最多 3 條**。
理由：本機常態就是多開，只顯示一條會在多個 session 之間跳來跳去。

**2026-09-21 Frank 改：拿掉 5 分鐘窗口，常駐顯示最近活動的 3 條**，session idle 之後不再消失
（collector 呼叫 `active_sessions(window_minutes=None)`）。不設窗口時仍依 mtime 排序、湊滿 3 條就停，
更舊的檔不得開啟（測試 `test_不設窗口時_湊滿_limit_後其餘檔不得被開啟`）。

entrypoint 以 `sdk-` 開頭的 session（Agent SDK／`claude -p` 叫出來、跑完即結束）不列入，也不佔 3 條上限（Frank 2026-09-21）。

### 11.3 效能（實測，不是估計）

按檔案 mtime 篩掉窗口外的檔，**只讀留下來那幾個檔的頭尾各數百 KB**。
2026-09-13 實測：115 個逐字稿檔中選出 4 個計算，**耗時 0.017 秒**。
🔴 **窗口外的檔不得被開啟**（SPEC §3），由測試 `test_窗口外的檔案不得被開啟` 守著。

### 11.4 state.json 欄位（§4.1 schema 的追加）

```json
"sessions": [
  { "project": "quantum", "tokens": 229567, "context_window": 1000000,
    "percent": 23.0, "model": "claude-opus-5[1m]",
    "last_active_at": "2026-09-13T01:00:00+08:00" }
]
```

`ok:false` 時仍須存在（空陣列）。完整契約見 `tests/test_session_context.py`。

---

## 12. Mac 移植（2026-09-15 追加）

### 12.1 平台差異
- 逐字稿目錄在 macOS 是 `-Users-<user>-...`，與 `-home-` 同規則反解；`~/Claude main/<專案>` 編碼成 `Claude-main-<專案>`，反解時去掉 `main-`。
- 反解有損（結果含 `--` 或以 `-` 開頭／結尾，例如中文專案名 `範例中文專案` → `------`）時，改讀該目錄最新逐字稿檔頭 64 KB 的第一個 `cwd`；`cwd` 的非英數字元換成 `-` 後須與目錄名完全相同才採用，取最後一層資料夾名，否則照舊用反解結果。無損的目錄不開檔。C、D 區塊共用 `transcript_scan.project_name`（Frank 2026-09-21）。
- 憑證：macOS 先查 Keychain（服務名 `Claude Code-credentials`，以 `/usr/bin/security` 讀取、逾時 10 秒），查不到才讀 `~/.claude/.credentials.json`。§5 安全約束不變。
- 前端：Übersicht widget（`widget/claude-usage.widget/`），collector 固定用 `/usr/bin/python3` 執行。
- 排程（Frank 2026-10-02）：collector 由 launchd（`install-mac.sh` 註冊，`StartInterval` 30 秒）執行，widget 的 `command` 只讀 state.json、**不得再執行 collector**。原因：Übersicht 在螢幕關閉時停止刷新，由 widget 帶動會讓 state.json 停在關螢幕前（2026-10-02 實測）。契約：`tests/test_install_mac.py`。

### 12.2 🔴 同一則回覆只算一次（修正 §2.2）
Claude Code 會把一則回覆的每個 content block 各寫成一行，每行帶同一個 `message.id` 與 usage；
串流中的行 `output_tokens` 尚未長完，最後一行才是最終值。2026-09-15 實測逐行累加使今日用量高估 3.81 倍（CLI）與 1.83 倍（Dispatch）。
- **同一個檔內同一個 `message.id` 只計一次，以最後出現的那一行為準**；增量掃描跨越同一則回覆時，後來的行取代先前的貢獻。
- 沒有 `message.id` 的行照舊逐行計。
- 今日、本週、專案排行、歷史帳本全部適用同一規則（成本算法只能有一套，§6.1）。
- 歷史帳本 `schema_version` 升為 **2**；讀到舊版帳本時自動全量重建一次（不是損毀，不得出現損毀提醒）。

### 12.3 Dispatch（Claude 桌面版）用量（Frank 2026-09-15 拍板）
資料來源：`~/Library/Application Support/Claude/local-agent-mode-sessions/<acct>/<org>/`
- 主 session：`agent/local_ditto_<org>/audit.jsonl`；派出的子 session：`local_<uuid>/audit.jsonl`。**只讀 `audit.jsonl`**。
- assistant 行 `message.usage` 與 CLI 同格式；子代理的行帶非 null 的 `parent_tool_use_id`；`system` 行的 `model` 是模型 id。
- ⚠️ 屬桌面版內部格式、未公開，改版可能失效；讀不到時該部分視為沒有資料，不得讓 collector 失敗。

用途：
- **B 成本／C 排行／歷史帳本**：全部 assistant 行（含子代理）計入，專案名一律 `Dispatch`。走增量掃描；**mtime 早於本週一（台灣時間）的檔不開啟**（實測 1257 檔／503MB，絕大多數是舊檔）。
- **D Session Context**：主 session 顯示為 `Dispatch`、子 session 為 `Dispatch 子任務`；context＝最後一則 `parent_tool_use_id` 為 null 的 assistant usage；分母依最後一筆 `system.model`，規則同 §11.1（Opus 5／Fable 5 系列不帶 `[1m]` 也是 1M；2026-09-15 實機套 200K 曾算出 110.3%）；查不到→null。與 CLI session 一起依 mtime 排序、共用窗口設定（2026-09-21 起不設窗口，見 §11.2）與 3 條上限；窗口外的檔不得開啟。

契約：`tests/test_dispatch.py`、`tests/test_dedupe.py`。

---

## 13. 跨機顯示對方的 session context（2026-10-02 追加）

Frank 同時在 Linux 與 M3 Mac 開 session，兩台 widget 要互相顯示對方的 D 區塊（Frank 2026-10-02 拍板）。
A 區塊額度是同一帳號、數字本來相同，**不合併**。

- **讀對方 collector 已算好的 `state.json`，不掃對方的逐字稿**：`/usr/bin/ssh -o BatchMode=yes -o ConnectTimeout=3 <target> cat .cache/claude-usage-widget/state.json`，argv 不經 shell，整體逾時 5 秒。
- **設定檔** `~/.config/claude-usage-widget/peer.json`：`{"ssh_target": "...", "label": "..."}`。**不進 repo**（repo 公開，主機與帳號不外流）；不存在或無效＝功能關閉。
- **只取對方的 `sessions` 與 `party` 中 `host` 為 `null` 的隊員（最多 8 位），絕不讀對方的 `peer`**（否則兩台互轉成迴圈）。逐筆驗型別、只帶白名單欄位、字串截 200 字、最多 3 條。
- 對方 `generated_at` 超過 600 秒＝過期，sessions 清空。
- **安靜失敗**：連不上／逾時／格式錯只記在 `peer.error`，不進 `state["errors"]`；前端在 `peer` 為 null、`ok:false` 或 sessions 為空時整段不畫。
- 顯示：本機 3 條之下加小標 `peer.label`，再列對方最多 3 條（Frank：本機＋對方各 3 條）。
- `state.json` 新增最上層 `"peer": null | {"label","ok","sessions","error","generated_at"}`；既有 `sessions` 不變。

- **防重疊執行**：desklet 每輪 spawn 不等上一輪，加了 ssh 後重疊機率變高 ⇒ `main()` 先對 `~/.cache/claude-usage-widget/collector.lock` 取非阻塞獨占 `flock`，拿不到就直接結束（回 0、不寫 state）。

契約：`tests/test_peer.py`。

---

## 14. Waycamp 旅人營地（Mac 版畫面，Frank 2026-12-31 拍板）

### 14.1 state.json 追加欄位（既有欄位不變，Linux desklet 照舊可讀）

- `limits[]` 加三欄：
  - `kind`：API 原值（`session`、`weekly_*`）。
  - `elapsed_percent`：這個窗口已過百分比；無從得知為 `null`。
  - `forecast`：`{"status": "ok"|"early"|"unknown", "percent_at_reset", "early_minutes"}`。用窗口開始至今的平均速度推算；已過不到 5%、沒有重置時間或數字是舊資料時為 `unknown`，不猜。
- `daily`：固定 7 筆 `{"date","usd"}`，由舊到新，最後一筆是今天。
- `party`：最多 8 筆 `{"id","project","job","hp","state","last_active_at","host","address","status"}`，另有 `party_more`（沒列出的人數）。
  - 兩小時內有活動的對話都入隊，沒有就是 0 人，不補位（Frank 2027-01-03）；另一台電腦的對話（§13）也入隊，`host` 為其名稱，本機為 `null` 且優先。
  - `hp`＝離自動壓縮還剩幾 %，跟 Claude Code 狀態列、Herdr 同一個算法；查不到分母為 `null`。分母預設：原生 1M 的新模型 40 萬，其他用模型容量；`~/.claude/settings.json` 的 `autoCompactWindow`（個別模型優先）有設就照設定。環境變數與關閉自動壓縮的情況不處理。`sessions[].percent` 仍以模型容量計算。
  - 主對話在等子代理時自己的檔不會更新，所以子代理的活動時間算進主對話。
  - 職業與站位記在 `party_jobs.json`，同一個對話固定。
  - `address`：這個對話所在的 Herdr 終端機位址，沒有為 `null`。`status`：Claude Code 自己記錄的狀態（`working`／`blocked`／`rest`；`shell` 算作業中、`waiting` 算等回應），不認得或沒有為 `null`。本機對話不在 `~/.claude/sessions/` 的執行中清單＝已經關掉，直接記 `rest`（Frank 2027-01-03）；清單讀不到或不完整、以及 Dispatch 的對話維持 `null`，由畫面用最近 5 分鐘有沒有活動判斷。詳見 §14.7。

### 14.2 畫面

- 外框固定 372×1011，內容變多時由各區塊讓位；人多時換鏡頭（1～3 近、4～5 中、6～8 遠），不放大外框。
- 大小可拉角落調整（Frank 2027-01-02）：整張等比例縮放，內部版面仍以 372×1011 計算。範圍 60%～200%，上限依當下桌面可用範圍計算（扣掉選單列與 Dock，每次重畫重讀；放不下時自動縮小）；角落停在對角線上離滑鼠最近的點；倍率存在 localStorage。把手在 `POSITION` 固定點的對角，放在卡片外層，放開時才不會誤開報表。拖拉期間把手要蓋滿螢幕，否則 Übersicht 發現滑鼠離開 widget 就停收滑鼠事件。
- 營火大小＝本次 session 剩餘額度；月亮（白天是太陽）位置＝窗口已過時間。不知道已過時間時月亮不畫，太陽停在正中央。
- 特效開關（Frank 2026-12-31）：卡片左下角「特效：全開／全關」，預設全開，選擇存在 localStorage。全開＝火焰＋旅人動作；全關＝完全靜止，旅人停在該動作的第一格。所有動畫只能掛在 `.fx-on` 底下。火焰換格對齊 0.25 秒，旅人的格數與節奏以 `scene.json` 的 `actions` 為準。
- 旅人三種動作：作業中＝揮武器（沒有武器的職業用職業動作）、需要使用者回應＝舉手、待機＝微動。每個職業一張橫向長條圖，由左到右依序是待機、舉手、作業中。
- 天色依電腦時鐘切換（Frank 2026-12-31）：06–17 點白天、17–19 點黃昏、19–24 點晚上、0–6 點半夜（城鎮熄燈）。各有一套天空、前景與人物圖（`assets/<天色>/`），營火、頭像共用。
- 美術檔由不公開的 Blender 腳本產生，座標在 `assets/scene.json`；程式只讀產出的檔。角色圖的授權見 `ART-NOTICE.md`。

### 14.3 額度 API 暫時失敗

有上次的資料就繼續顯示並附訊息，節流期間訊息持續存在，不做預估。

### 14.4 Haiku 5.5 長輸入價

單次輸入（input＋cache 寫入＋cache 讀取）超過價目表的 `long_over` 時，用量記在「模型名`#long`」並套用該筆價格。逐則回覆判斷，不看加總；畫面併回同一列。

### 14.5 快取與帳本

- `file_offsets.json` 只留本週明細；offset 照留，不造成重讀。
- 歷史帳本 `schema_version` 升為 **4**。從第 3 版重建時同一天取總量較大的一份，並先備份成 `history.v3.json`。

### 14.6 報表頁「夜晚小鎮」

一扇窗一天、一棟樓一週，共 13 週；亮度依畫面內最高日分級。專案排行只顯示 token 占比：帳本沒有「專案×模型」的分項，算不出金額。頁面自足、不連外，內容沒變就不重寫。

### 14.7 與 Herdr 旅人卡片同步（選用，Frank 2026-12-31）

兩邊必須能各自獨立運作：沒有 Herdr、`hc` 壞掉或卡住、名冊不存在時，照常顯示且不報錯。

- 動作來源依序：`hc ls --json` 的 `terminals[].status`（`working`、`blocked`，其餘當待機）→ `party[].status` → `party[].state`。widget 每 2 秒讀一次，`hc` 1 秒沒回應就放棄。
- 對話對應：`~/.config/herdr-app/data/traveler/sessions/<address>.json` 的 `sessionId`，只查 `hc ls` 列出的本機位址。快取沒有 `sessionId` 時（舊版、背景對話），改用 `sessionName` 對 `~/.claude/sessions/` 的 `name`，兩邊都唯一才算。
- 另一台的對話：對方在自己的 `party` 帶本機位址，這台用 `hc ls` 的「機器名/位址」對上；兩台遠端位址相同就不對。兩台都要是有這個欄位的版本。
- 職業：同資料夾的 `roster.json`（`version` 必須是 1）優先，可以重複；其他人保住自己原本的職業。
- `~/.claude/sessions/` 只開 `<數字>.json`，不得開同資料夾的 `.key`。
- 對話編號、工作目錄與 Herdr 的分頁名稱不得寫進 `state.json` 或顯示在畫面上。

契約：`tests/test_herdr_link.py`、`tests/test_peer_party.py`、`tests/view_herdr.test.js`。

## 15. 其他工具的額度（Frank 2026-12-31 選定版面 B）

顯示 Codex 與 Antigravity 的額度。沒裝就沒有那一列，也不報錯。opencode 本機沒有額度資料，不做。

### 15.1 介面

`collector/other_tools.py`：`collect(home, cache_dir, now) -> (rows, errors)`；`AGY_PATHS`（依序找的執行檔路徑）與 `AGY_TIMEOUT`（秒）是模組常數。

`state["tools"]`，順序固定為 codex、antigravity，每筆：
`{"id","label","percent","severity","window_minutes","resets_at","seen_at","elapsed_percent","forecast"}`

- `percent` 是**已用**百分比（四捨五入到小數一位）。`null`＝沒有可用的數字：`seen_at` 有值代表已過重置時間，`seen_at` 也是 `null` 代表從沒查到過。
- `seen_at` 是數字產生的時間。超過 15 分鐘的數字不預估。
- 有多個窗口時取用得最兇的；已過重置時間的不參加比較。
- 這裡的失敗不影響 `ok`；原始錯誤輸出不得寫進 `errors`。

### 15.2 來源

- Codex：`~/.codex/sessions/**/*.jsonl` 裡 `token_count` 事件的 `rate_limits`。依修改時間從新到舊最多看 10 個檔、每檔只讀尾端 1MB。只有使用 Codex 時才會更新。
- Antigravity：`agy -p /usage --output-format json`，每 10 分鐘最多一次，失敗也算一次；在快取資料夾裡執行。逾時要把整組行程收掉。沒登入時 `agy` 會開瀏覽器，所以 macOS 上要用 `sandbox-exec` 擋住開啟其他程式（`/usr/bin/open` 與 `lsopen`）；其他系統擋不住，所以不查。
  問之前先記下時間，記不住就不問。`brew` 升級 `agy` 後第一次執行，macOS 可能跳出「要打開嗎」的確認視窗，這個擋不到，升級後先自己跑一次 `agy`。結果存 `tools_cache.json`（0600），只存算好的數字。
- 兩者都沒有官方格式保證，壞掉時先懷疑格式變了。憑證檔一律不讀。

### 15.3 畫面

有其他工具時，額度區改成兩條大列＋最多三條單行（Claude 的第三條、Codex、Antigravity），區塊總高 168 不變；沒有其他工具時維持原本三條大列。
單行右側文字依序：已用完 → 會提早用完 → 沒有數字的原因 → 重置時間。數字超過 15 分鐘時該行調暗，資料時間放在 `title`（Frank 2026-12-31）。完整資訊放 `title`。

契約：`tests/test_other_tools.py`、`tests/view_tools.test.js`。
