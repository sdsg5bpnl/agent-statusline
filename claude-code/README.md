# Claude Code 狀態列

Claude Code 的狀態列 mod，用一行顯示目前 session 的狀態。[回到專案首頁](../README.md)

![Claude Code 狀態列](../assets/claude-code.svg)

- 左側：專案路徑與 git branch（有未提交修改時加 `*`）、模型與 effort、context 用量、prompt cache 剩餘時間、本次 session 花費、是否正在回應。
- 右側：5 小時與 7 天的額度用量和重置時間，靠右對齊。用量低於 50% 綠色，50% 以上黃色，80% 以上紅色。

狀態列下方預設留一行空白，和底下的模式提示隔開。

只在終端機的 Claude Code 顯示。桌面版 app 的 Code 分頁會載入這個 plugin，但不提供狀態列，畫面上不會出現。

分隔線 `│` 隔開的每一段是一個區塊。視窗寬度不夠時以區塊為單位換行，區塊內的文字不會被拆開；右側額度先接在左側最後一行的右邊，放不下才自成一行，仍靠右。單一區塊比整行還寬時，超出的部分以 `…` 截斷。

git 狀態、模型與 effort 每 5 秒重讀一次；`/model`、`/effort`、`/fast` 執行完會立即刷新。

prompt cache 的剩餘時間是這個對話的 cache 還能保留多久：每次請求都會重新計時（依 Claude Code 寫入時用的存活時間，5 分鐘或 1 小時），剩不到 `cache.warnMinutes`（預設 5 分鐘）時變黃色，過期顯示紅色 `exp.`；目前模型還沒有 cache 時顯示 `--`（新 session 還沒回應，或剛切到這個 session 裡沒用過的模型）。過期後下一則訊息要把整段 context 重新寫入 cache，context 越大越慢，也吃越多額度，這時可以考慮先 `/compact` 或開新 session。倒數每 5 秒更新，只顯示到分鐘。

cache 依模型分開：切換模型後顯示新模型自己的倒數，切回原本的模型時，它的 cache 還沒過期就接著倒數。不過切走期間新增的對話，原本的模型沒有 cache，回來後的第一則仍要寫入這一段。`/model` 切換後立即更新，用選單切換時 5 秒內跟上；`claude-opus-5-5` 與 `claude-opus-5-5[1m]` 這類只差後綴的視為同一個模型。

cache 是每個 session 各自的，不在 session 之間共用：prompt cache 依請求開頭的內容比對，不同 session 的對話內容不同，system prompt 也帶著各自的工作目錄與 git 狀態，實際上幾乎不會讀到彼此的 cache。所以這個欄位只看自己 session 的數字，不像額度那樣透過 plugin store 共用。

5h／7d 額度是帳號層級的數字，只會隨 API 回應更新。同時開多個 session 時，任一 session 拿到新讀數就寫進各 session 共用的 plugin store，其他 session 在 5 秒內跟上，所以每個 session 都顯示最新的那一筆。窗口過了重置時間就顯示 `--`，等下一次回應帶回新數字。

## 自訂版面

在 `~/.claude/statusline.json` 寫下版面，存檔後 5 秒內套用；沒有這個檔案時用預設版面。預設版面等同：

```json
{
  "lines": [
    "{repo} {model} {context} {cache} {cost} {status} || {5h} {7d}",
    ""
  ],
  "cache": { "warnMinutes": 5 }
}
```

- `lines` 的每個字串是一列，由上往下排；空字串 `""` 是一行空白。
- `{名稱}` 是一個區塊，區塊之間自動加 `│`。
- `||` 左邊的區塊靠左，右邊的靠右；沒有 `||` 時整列靠左。
- 其他文字照原樣顯示，黏在後面那個區塊的前面，換行時一起移動；寫在最後一個區塊之後的文字則黏在它後面。例如 `用量 {5h}` 顯示成 `用量 5h 42%`。區塊不顯示時（例如 `{repo}` 不在 git repo 裡），黏著它的文字也不顯示。
- 區塊之間的 `│` 會自動加上，不用自己寫。

| 區塊 | 內容 |
| --- | --- |
| `{repo}` | 專案路徑與 git branch，不在 git repo 時不顯示 |
| `{model}` | 模型與 effort |
| `{context}` | context 用量 |
| `{cache}` | prompt cache 剩餘時間 |
| `{cost}` | 本次 session 花費 |
| `{status}` | 是否正在回應 |
| `{5h}`、`{7d}` | 額度用量與重置時間 |

`cache.warnMinutes`：cache 剩不到幾分鐘時變黃色，預設 5；設成 0 表示不提前提醒，只在過期時變紅。

可以只寫 `cache`，沒寫 `lines` 時版面照預設。

拼錯的區塊名稱會以紅色 `{名稱}?` 顯示；檔案不是合法的 JSON、`lines` 不是字串陣列或選項的值不合法時，最上面顯示紅色錯誤訊息，寫錯的那一項用預設值，其他照設定。狀態列最多五行，超過的列不顯示。

範例：上下各空一行，模型與額度分兩列：

```json
{
  "lines": [
    "",
    "{repo} || {status}",
    "{model} {context} {cost} || {5h} {7d}",
    ""
  ]
}
```

## 安裝

這個 mod 由 repo 根目錄的 `.claude-plugin/marketplace.json` 發布，marketplace 名稱是 `agent-statusline`。

1. 加入 marketplace，擇一：

   ```bash
   # 本機已有 checkout
   claude plugin marketplace add ~/codes/agent-statusline

   # 從 GitHub
   claude plugin marketplace add sdsg5bpnl/agent-statusline
   ```

2. 安裝 mod（預設裝在 user 範圍，所有專案都會載入）：

   ```bash
   claude plugin install statusline@agent-statusline
   ```

3. 在 Claude Code 裡執行 `/reload-plugins`，或重開一個 session。

也可以在 Claude Code 裡用斜線指令完成：

```
/plugin marketplace add ~/codes/agent-statusline
/plugin install statusline@agent-statusline
/reload-plugins
```

## 更新

- 從本機資料夾加入：Claude Code 直接讀這個資料夾，改完執行 `/reload-plugins` 就會生效。
- 從 GitHub 加入：改動推上 GitHub 後執行下列指令，再 `/reload-plugins`。`update` 依版本號判斷有沒有新版，升版規則見[專案首頁](../README.md#開發)。

  ```bash
  claude plugin marketplace update agent-statusline
  claude plugin update statusline@agent-statusline
  ```

## 移除

```bash
claude plugin uninstall statusline@agent-statusline
claude plugin marketplace remove agent-statusline   # 連 marketplace 一起移除時才需要
```

## 測試

在 repo 根目錄執行：

```bash
claude plugin test claude-code
```
