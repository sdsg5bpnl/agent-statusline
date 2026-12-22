# Codex CLI 狀態列

透過 Codex 的 stdio MCP provider，在終端機底部顯示目前對話的狀態。[回到專案首頁](../README.md)

![Codex CLI 狀態列](../assets/codex-cli.svg)

配色規則與其他版本相同，不隨 Codex 的 `/theme` 改變。Codex 沒有暗色文字樣式，次要文字改用固定灰色 `#808080`。

## 安裝與啟用

以 Codex CLI 0.179.0 為準。需要 Python 3.8 以上版本和 Git，無須安裝 Python 套件，也不用自己 clone。

```bash
codex plugin marketplace add sdsg5bpnl/agent-statusline
codex plugin add statusline@agent-statusline
```

重開 Codex CLI，輸入 `/statusline`，選 **Choose a status line provider** → **Agent Statusline**，按 Esc 回到輸入框。只需要選一次。啟用後，Codex 會把目前對話的狀態交給本機腳本。

也可以不開選單，直接在 `${CODEX_HOME:-$HOME/.codex}/config.toml` 的 `[tui]` 底下新增或更新這個鍵，沒有 `[tui]` 就先建立：

```toml
status_line_provider = { server = "agent-statusline", tool = "statusline" }
```

如果找不到選項，用 `codex features list` 確認 `plugins` 與 `tui_extensions_statusline` 已啟用，再用 `codex mcp get agent-statusline` 檢查 `cwd` 是否指向外掛快取。

之前用 `codex mcp add` 註冊過 checkout 的話，裝完外掛後執行 `codex mcp remove agent-statusline` 再重開，否則 Codex 仍會執行舊的 checkout（見[從本機 checkout 執行](#從本機-checkout-執行)）。

有自訂 `CODEX_HOME` 時，請在啟動 Codex 的環境 `export` 它，外掛會轉交給腳本。

## 更新

```bash
codex plugin marketplace upgrade agent-statusline
```

完成後重開 Codex。

## 自訂版面

預設版面等同以下設定。要調整時建立 `~/.codex/statusline.json`（自訂 Codex 家目錄時使用 provider 所在環境的 `$CODEX_HOME/statusline.json`）。

```json
{
  "lines": [
    "{repo} {model} {context} {cost} {status} || {5h} {7d}"
  ]
}
```

每個字串代表一列，最多五列。`||` 將同一列的左右兩組分開，組內自動加上 `│`。版面檔會在下一次刷新時重讀。Codex CLI 0.179.0 實測只顯示第一列，超出時會顯示 `…`。窄視窗建議縮成一列，只留常看的欄位。

```json
{
  "lines": [
    "{model} {context} || {5h} {7d}"
  ]
}
```

| 區塊 | 顯示內容 |
| --- | --- |
| `{repo}` | 工作目錄、Git 分支與未提交變更標記 `*` |
| `{model}` | 模型名稱與推理強度 |
| `{context}` | 已使用的 token、context 容量與用量百分比 |
| `{cost}` | 本次對話費用，原生值顯示 `cost $0.42`，本機估算顯示 `cost ≈$0.42` |
| `{status}` | 閒置時顯示 `○ idle`，其他狀態顯示 Codex 回報的名稱 |
| `{5h}`、`{7d}` | 已用額度與本機時區的重置時間 |

額度優先採用 `codex` 群組，找不到時只在群組唯一時使用該群組。用量達 50% 顯示黃色，達 80% 顯示紅色。已過重置時間的讀數顯示 `--`。

區塊名稱拼錯時顯示紅色 `{名稱}?`。設定檔格式錯誤時，腳本會顯示警告並使用預設版面。

Codex 的狀態資料沒有 prompt cache 到期時間，因此沒有 Claude Code 版的 `{cache}` 倒數。費用和額度依帳號與對話資料而定，缺值顯示 `--`。

## 費用與恢復對話

費用依對話 ID 累計。關閉 CLI 後用 `codex resume` 選回原對話，腳本會從保留的紀錄重建金額。開新對話會分開計算。更新程式或價格表後，重啟 provider 才會套用，既有紀錄也會按新價格重算。

1. 優先顯示 Codex 提供的 `thread.usage.cost.total_cost_usd`，包含零元。
2. 缺值時，從本機 `$CODEX_HOME/sessions/YYYY/MM/DD/rollout-*-<對話 ID>.jsonl` 讀取 `token_usage_record`。依回應 ID 去重，按各次請求的模型和服務層級計算。首次載入後只讀新增內容，不另存對話。
3. 找不到或無法開啟紀錄、沒有逐筆用量時，用 `thread.usage.total` 和目前模型、速度估算。累計資料無法還原歷史模型和單次請求長度，這時採短上下文費率。若已發現逐筆資料缺漏、無法定價或 token 不一致，顯示 `cost --`，避免只算部分金額。

`≈` 代表文字 token 的 API 等值估算，不代表訂閱實際扣款。輸入分為一般、快取讀取和快取寫入，快取寫入採 30 分鐘費率，推理 token 已包含在輸出。單次輸入超過 272,000 tokens 時，整次請求的輸入與快取費率乘 2，輸出乘 1.5。依紀錄的服務層級套用 Fast 倍率，缺少層級時採 Standard。未計入工具、地區加價或其他折扣。

[pricing.json](./pricing.json) 的單位是美元／百萬 tokens。`input`、`read`、`write`、`output` 分別是一般輸入、快取讀取、快取寫入、輸出單價，`fast` 是倍率。更新時請核對 [OpenAI 模型頁](https://developers.openai.com/api/docs/models/gpt-6.3-astra)（替換網址末段的模型 ID）和 [Fast mode 定價](https://developers.openai.com/api/docs/guides/fast-mode)，並更新 `checked` 日期。沒有對應單價或倍率時保留 `--`。

## 移除

先在 `/statusline` 選 **Choose a status line provider** → **Default status line**，再執行：

```bash
codex plugin remove statusline@agent-statusline
codex plugin marketplace remove agent-statusline
```

## 從本機 checkout 執行

要修改程式時，可以改為直接註冊 checkout 裡的腳本。在 repo 根目錄執行，之後保留這個資料夾：

```bash
codex mcp add agent-statusline --env "CODEX_HOME=${CODEX_HOME:-$HOME/.codex}" -- python3 -u "$PWD/codex-cli/statusline.py"
```

手動註冊的同名項目優先於外掛。改完程式後重開 Codex 生效。要換回外掛版時，執行 `codex mcp remove agent-statusline` 再重開。

發布新版的規則見[專案首頁](../README.md#開發)。

## 測試

```bash
python3 -B -m unittest discover -s codex-cli/tests -v
```
