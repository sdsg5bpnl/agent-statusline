# Antigravity CLI 狀態列

Antigravity CLI（`agy`）的自訂狀態列，用一行顯示目前 session 的狀態。[回到專案首頁](../README.md)

![Antigravity CLI 狀態列](../assets/antigravity-cli.svg)

- 左側：專案路徑與 git branch（有未提交修改時加黃色 `*`）、模型與 effort、context 用量、本次 session 預估花費、agent 狀態。
- 右側：目前模型所屬配額群組（Gemini 或 3p）的 5 小時與 7 天額度用量和重置時間，靠右對齊。用量低於 50% 綠色，50% 以上黃色，80% 以上紅色。

分隔線 `│` 隔開的每一段是一個區塊。終端機寬度不夠時以區塊為單位換行，區塊內的文字不會被拆開；右側額度先接在左側最後一行的右邊，放不下才自成一行，仍靠右。單一區塊比整行還寬時，超出的部分以 `…` 截斷。

> Antigravity CLI 的狀態列 JSON payload 不提供 prompt cache 到期時間，因此預設版面不包含 `{cache}`。

## 自訂版面

在 `~/.gemini/antigravity-cli/statusline.json` 寫下版面；沒有這個檔案時用預設版面。預設版面等同：

```json
{
  "lines": [
    "{repo} {model} {context} {cost} {status} || {5h} {7d}"
  ]
}
```

- `lines` 的每個字串是一列，由上往下排；空字串 `""` 是一行空白。
- `{名稱}` 是一個區塊，區塊之間自動加 `│`。
- `||` 左邊的區塊靠左，右邊的靠右；沒有 `||` 時整列靠左。
- 其他文字照原樣顯示，黏在後面那個區塊的前面，換行時一起移動；寫在最後一個區塊之後的文字則黏在它後面。區塊不顯示時（例如 `{mode}` 在預設模式下），黏著它的文字也不顯示。

| 區塊 | 內容 |
| --- | --- |
| `{repo}` | 專案路徑與 git branch（含 dirty `*`），沒有工作目錄時不顯示 |
| `{model}` | 模型名稱與 effort |
| `{context}` | context 用量與百分比（70% 以上黃色，85% 以上紅色） |
| `{cost}` | 本次 session 預估花費（優先讀 CLI 回傳的 `cost.total_usd`，顯示 `cost $0.42`；缺漏時依 `transcript.jsonl` 各輪模型與 token 套官方 API 單價估算，讀不到再退回 `context_window` 累計 token，估算值以 `cost ≈$0.42` 標示） |
| `{status}` | agent 狀態（`○ idle`、`● thinking`、`● tool`、`● confirm`、`● review`、`● error`） |
| `{5h}`、`{7d}` | 目前模型群組的額度用量與重置時間 |
| `{mode}` | 選用：Shift+Tab 切換的模式（`plan`、`auto`、`accept-edits`），預設模式不顯示 |
| `{sandbox}` | 選用：終端機 sandbox 啟用時顯示 `sandbox`，未啟用時不顯示 |

拼錯的區塊名稱會以紅色 `{名稱}?` 顯示；檔案不是合法 JSON 或 `lines` 不是字串陣列時，最上面顯示紅色錯誤訊息並退回預設版面。狀態列最多五行，超過的列不顯示。

## 安裝

需要 Python 3 和 Git，無須安裝 Python 套件，也不用自己 clone。

1. 在終端機安裝，檔案會放到固定位置 `~/.gemini/config/plugins/agent-statusline/`：

   ```bash
   agy plugin install https://github.com/sdsg5bpnl/agent-statusline/tree/main/antigravity-cli
   ```

   網址要包含結尾的 `/tree/main/antigravity-cli`。只給 repo 首頁時，`agy` 會把 Claude Code 版也一起裝進來。

2. 在 `agy` 裡啟用，只需要做一次（`agy` 的外掛不能自動設定狀態列）：

   ```text
   /statusline ~/.gemini/config/plugins/agent-statusline/statusline.py
   ```

`agy` 以 HTTPS 下載。安裝 private 儲存庫時，需先設定 Git 的 HTTPS 認證，例如執行 `gh auth setup-git`。

## 更新

重跑同一行安裝指令。檔案會就地覆蓋、路徑不變，不用重新啟用：

```bash
agy plugin install https://github.com/sdsg5bpnl/agent-statusline/tree/main/antigravity-cli
```

## 移除

先在 `agy` 裡執行 `/statusline delete` 恢復內建狀態列，再到終端機移除檔案：

```bash
agy plugin uninstall agent-statusline
```

## 從本機 checkout 執行

要修改程式時，在 `agy` 裡直接指向 checkout 的腳本，改完存檔後，下次狀態更新就會套用，不用重開 `agy`：

```text
/statusline ~/codes/agent-statusline/antigravity-cli/statusline.py
```

發布新版的規則見[專案首頁](../README.md#開發)。

## API 價格表與更新 SOP

訂閱制方案（例如 Google AI Pro）下 `agy` 不會回傳 `payload.cost`，`{cost}` 會改由本機 `transcript.jsonl`（或 `context_window`）的 token 數搭配同目錄的 [`pricing.json`](./pricing.json) 估算等值 API 費用。

### 檔案結構

`pricing.json` 的單價單位統一為 **USD / 1M tokens**：

```json
{
  "id": "gemini-4-neon",
  "match": ["gemini", "neon"],
  "input_per_m": 3.0,
  "output_per_m": 15.0,
  "cache_read_per_m": 0.15,
  "cache_write_per_m": 3.0
}
```

- `match`：不區分大小寫、連字號與底線的關鍵字陣列，全部命中即匹配。
- **比對順序即陣列順序**：若同家族出現不同單價的新版本（例如特定版本號），把較精確的規則放在前面。
- 找不到對應規則的模型會安全退回顯示 `cost --`。

### 價格更新 SOP

1. **查核官方定價**：
   - Gemini 系列：https://aistudio.google.com/docs/models/
   - Claude 系列：https://docs.anthropic.com/en/docs/about-claude/pricing
2. **更新 `pricing.json`**：
   - 修改既有模型的 `input_per_m`、`output_per_m`、`cache_read_per_m`、`cache_write_per_m`，或新增模型規則（特定版本規則放前面）。
   - 將檔案頂部的 `updated_at` 改為本次核對日期（`YYYY-MM-DD`）。
3. **跑測試驗證**：
   ```bash
   python3 -m unittest discover -s antigravity-cli/tests -v
   ```
   - 若調整了既有測試案例使用的單價（目前測試涵蓋 `gemini-4-carbon`、`gemini-4-neon`、`gemini-4-hydrogen`），同步更新 `tests/test_statusline.py` 的預期金額。

## 測試

```bash
python3 -m unittest discover -s antigravity-cli/tests -v
```
