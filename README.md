# Waycamp｜旅人營地

[English](README.en.md)

Waycamp 把你的 Claude Code 用量放上桌面：macOS 是一座旅人營地，Linux 是 Cinnamon 的 desklet。

在 Linux Cinnamon 桌面上常駐顯示 [Claude Code](https://claude.com/claude-code) 用量的 desklet（小工具）：額度使用率、成本估算、各專案 token 排行、每個對話當下的 context 佔用，外加可點開的歷史週報。不用開瀏覽器、不用打指令，桌面上隨時看得到。

![license](https://img.shields.io/badge/license-Apache%202.0-blue)

## 功能

- **額度使用率**：5 小時 session 限額、每週總限額、分模型週限額，各自有進度條與「幾小時後重置」倒數
- **成本估算**：今日 / 本週花費的美金估算，附分模型明細（僅供參考，Max 訂閱制不會照這個金額收費）
- **專案排行**：今日 token 用量 Top 5 專案
- **Session Context**：目前還在進行中的對話各自用掉多少 context，以及佔 context 視窗的比例（例 `13.5% of 1M`）。顯示最近 5 分鐘內有活動的對話，最多 3 個
- **歷史週報**：點一下 desklet 用瀏覽器開啟本機產生的 HTML 週報，按週彙總 token 與金額

## 環境需求

- Linux 桌面環境 **Cinnamon 6.6 以上**
- **Python 3.9 以上**（本機以 3.12 測試，執行期不需要任何第三方套件，只用標準庫）
- 已經登入過的 [Claude Code CLI](https://claude.com/claude-code)（讀取 `~/.claude/.credentials.json` 裡的 OAuth token 來查額度）

## 安裝

⚠️ desklet 內部把 collector 的路徑寫死在 `~/Claude/claude_usage_widget`，所以這個 repo **必須 clone 到這個固定路徑**才能正常運作。

```bash
mkdir -p ~/Claude
git clone https://github.com/franky5440-afk/waycamp.git ~/Claude/claude_usage_widget
cd ~/Claude/claude_usage_widget

# 建立 venv（執行期不需要裝任何套件，只是配合 desklet 寫死的路徑）
python3 -m venv .venv

# 想跑測試才需要裝這個
.venv/bin/pip install pytest

# 複製 desklet 檔案到 Cinnamon 的 desklets 目錄
./install.sh
```

安裝完之後：

1. 打開 Cinnamon 設定 → Desklets（小工具）
2. 在「可用的 Desklets」找到「Waycamp（Claude 用量監控）」，新增到桌面
3. 讓 collector 有資料可顯示：手動跑一次，或加進 crontab 排程

   ```bash
   cd ~/Claude/claude_usage_widget && .venv/bin/python -m collector.main
   ```

   排程範例（每分鐘跑一次）：

   ```
   * * * * * cd ~/Claude/claude_usage_widget && .venv/bin/python -m collector.main
   ```

4. 右鍵點桌面上的 desklet → 設定，可調整更新間隔、要不要顯示成本 / 專案排行 / Session Context、寬度

## 架構

兩層架構，用一個 JSON 檔接起來：

- **collector**（Python）：定期打 Usage API 查額度百分比、增量掃描 `~/.claude/projects/**/*.jsonl` 逐字稿算 token 與成本，寫成 `~/.cache/claude-usage-widget/state.json`
- **desklet**（GJS / Cinnamon）：讀 `state.json` 畫出畫面，不直接碰任何憑證或逐字稿

完整規格見 [SPEC.md](SPEC.md)。

## macOS（Übersicht）

需求：macOS、已安裝 [Übersicht](https://tracesof.net/uebersicht/)，以及 Python 3。從本 repo 根目錄執行：

```bash
./install-mac.sh
```

![macOS 版：Waycamp 旅人營地（畫面為示範資料）](docs/mac-widget.webp)

腳本會在 Übersicht widgets 目錄建立指向本 repo 的 symlink，並註冊 launchd 定時工作。collector 會在背景每 30 秒執行一次，即使螢幕關閉也會照常更新；widget 只讀取 state.json（有裝 Herdr 時另外讀它的即時狀態，見下方）。重新載入 Übersicht 後，點擊 widget 可開啟本機報表頁。首次更新時 macOS 可能跳出「允許存取鑰匙圈」視窗，請按「永遠允許」。

launchd 會固定使用 `/usr/bin/python3` 執行 collector，因為 macOS 其他 Python 可能缺少 API 所需的 CA 憑證。

- **repo 位置**：launchd 會以你的身分每 30 秒執行 repo 裡的 collector，請把 repo 放在自己的家目錄底下，不要放在 `/tmp`、`/Users/Shared` 這類其他人也能寫入的位置。
- **移除**：執行 `launchctl bootout gui/$(id -u)/com.github.franky5440-afk.claude-usage-widget`，再刪除 `~/Library/LaunchAgents/com.github.franky5440-afk.claude-usage-widget.plist` 與 `~/Library/Application Support/Übersicht/widgets/claude-usage.widget` symlink。

- **怎麼看**：營火大小是本次 session 剩餘的額度，月亮（白天是太陽）的位置是這段時間過了多久；一位旅人是一個對話，HP 是離自動壓縮還剩多少 context。照目前速度會提早用完時，額度列會出現橘色提醒。同時進行的對話變多時鏡頭會拉遠，外框大小不變。天色跟著電腦時間走：白天、黃昏、晚上，半夜城鎮會熄燈。
- **旅人的動作**：作業中會揮武器或做職業動作，等你回應時會舉手（隊伍列顯示「需要你」），待機時只有微動。
- **搭配 Herdr（選用）**：如果有用 [Herdr](https://github.com/franky5440-afk/herdr-traveler) 的旅人卡片，兩邊同一個對話會是同一個職業、做同一種動作，約 2 秒更新一次。沒有 Herdr 也能完整使用，動作改讀 Claude Code 自己的狀態，約 30 秒更新一次。
- **報表頁**：一扇窗是一天，一棟樓是一週，燈越亮用得越多；點窗戶看當天各模型的花費估算。

  ![報表頁：夜晚小鎮（畫面為示範資料）](docs/mac-report.webp)
- **特效開關**：按卡片左下角的「特效：全開／全關」。全開時營火會燒、旅人會動；全關時畫面完全靜止，只有資料照常更新。系統開了「減少動態效果」時一律不動。

  特效的負擔是在這個環境量的：Mac mini（Apple M6，12 核、16GB）、macOS 27.4、Übersicht 1.6、螢幕 3360×1890（Retina 2 倍）60Hz、畫面上 5 位旅人。各量 3 次、每次 8 秒取平均，單位是「一顆核心的百分比」：

  | | widget 本身 | 系統畫面（WindowServer，含其他視窗） |
  |---|---|---|
  | 全開 | 8.2% | 22.2% |
  | 全關 | 1.2% | 16.1% |

  也就是特效大約多用一顆核心的 13%（整台約 1.1%）。數字會隨當時開的視窗浮動，舊機器上可能更高，我們沒有實測過。如果覺得負擔太大，請先切到「全關」，並[開 issue](https://github.com/franky5440-afk/waycamp/issues) 告訴我們機型、macOS 版本和大概的 CPU 用量，我們會再修正。
- **大小**：拉卡片右下角的斜線把手，整張會等比例放大縮小（60%～200%，不會超出螢幕），放開後會記住。
- **位置**：不能用滑鼠拖拉。要換位置，改 `widget/claude-usage.widget/index.jsx` 最上面的 `POSITION`（預設左上角 `{ top: 20, left: 20 }`，右下角例如 `{ bottom: 20, right: 20 }`），存檔後自動生效。
- **開機自動啟動**：Übersicht 預設不會隨開機啟動。到「系統設定 → 一般 → 登入項目」把 Übersicht 加進去。
- **憑證**：macOS 先讀鑰匙圈裡 Claude Code 的登入資訊，讀不到才讀 `~/.claude/.credentials.json`，一樣只讀不寫。
- **Dispatch 用量**：若有使用 Claude 桌面版的 Dispatch，它的 token 會一併計入成本估算與專案排行（顯示為 `Dispatch`），進行中的對話也會列在 Session Context 與隊伍。這部分讀的是桌面版在本機的內部紀錄檔，格式未公開，桌面版改版後可能暫時讀不到。

### 額度百分比 vs. Session Context 百分比

這兩個數字長得像，但**意義完全不同**，別搞混：

| | 額度使用率 | Session Context |
|---|---|---|
| 代表什麼 | 計費窗口用掉多少配額 | 這個對話目前佔掉多少 context 視窗 |
| 什麼時候歸零 | 時間到了自動重置 | 對話壓縮（compaction）後會掉下來 |
| 資料來源 | Usage API | 逐字稿裡最後一則回覆的 usage 欄位 |

Context 佔用＝最後一則回覆的 `input_tokens + cache_read_input_tokens + cache_creation_input_tokens`。
分母從逐字稿裡的 model id 判斷（帶 `[1m]` 就是 1,000,000，否則 200,000）；
**判斷不出來時只顯示 token 數、百分比留白**，不會猜一個分母湊數。

## 安全性

- **憑證只讀不寫**：只讀 `~/.claude/.credentials.json` 的 `accessToken`，不會嘗試 refresh 或改寫它
- **token 絕不落地**：不寫進 log、`state.json`、錯誤訊息或任何檔案
- **只對外連一個網域**：`api.anthropic.com`，沒有任何遙測或其他連線
- `state.json` 寫入時權限固定為 `0600`

## 免責聲明

顯示的成本估算是**參考值**，不是官方帳單。實際計費以 Claude 帳戶的訂閱方案為準。

## 授權

程式碼採用 [Apache License 2.0](LICENSE)。**角色圖不在此範圍**：保留所有權利，只能隨 Waycamp 安裝使用，不能用在別處、單獨散布或販售，詳見 [ART-NOTICE.md](ART-NOTICE.md)。
