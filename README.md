<div align="center">

<img src="claude-code/.claude-plugin/icon.png" width="88" alt="">

# agent-statusline

**一套版面，三個 coding agent 的狀態列**

模型、context、花費與額度，在 Claude Code、Codex CLI、Antigravity CLI 裡用同一種排法呈現。

![Claude Code](https://img.shields.io/badge/Claude_Code-2.1.355-d97757)
![Codex CLI](https://img.shields.io/badge/Codex_CLI-0.179.0-10a37f)
![Antigravity CLI](https://img.shields.io/badge/Antigravity_CLI-1.6.2-4285f4)
![License: MIT](https://img.shields.io/badge/License-MIT-lightgrey)

[安裝](#安裝) · [自訂版面](#自訂版面) · [支援的區塊](#支援的區塊) · [開發](#開發)

<img src="assets/overview.svg" width="100%" alt="Claude Code、Codex CLI 與 Antigravity CLI 的狀態列">

</div>

## 特色

- **一眼看完**：專案與 git 分支、模型與 effort、context、花費、agent 狀態，以及 5 小時與 7 天額度和重置時間。
- **同一套版面語法**：用一行 `{model} {context} || {5h}` 決定顯示什麼、放在哪一側。
- **顏色只留給重點**：平常是預設文字色與暗灰，綠、黃、紅只用在狀態、額度與警戒。
- **接近上限會變色**：context 與額度依用量轉黃、轉紅，Claude Code 版還會倒數 prompt cache。
- **沒有帳單也能估**：Codex 與 Antigravity 沒提供花費時，用本機紀錄與價格表估算，並以 `≈` 標示。
- **不用裝額外套件**：Python 版只用標準函式庫，Claude Code 版以 plugin 安裝。

<img src="assets/warning.svg" width="100%" alt="context 88% 與 5 小時額度 91% 顯示紅色，cache 剩 3 分鐘與 7 天額度 78% 顯示黃色">

## 安裝

直接從 GitHub 安裝，不用自己 clone。選你用的 agent，彼此獨立，可以只裝一個。Codex 與 Antigravity 版需要 Git 和 Python 3（Codex 版需 3.8 以上）。

### Claude Code

```bash
claude plugin marketplace add sdsg5bpnl/agent-statusline
claude plugin install statusline@agent-statusline
```

在 Claude Code 裡執行 `/reload-plugins` 就會出現。[完整說明 →](claude-code/README.md)

### Codex CLI

```bash
codex plugin marketplace add sdsg5bpnl/agent-statusline
codex plugin add statusline@agent-statusline
```

重開 Codex，在 `/statusline` 選 **Choose a status line provider** → **Agent Statusline**，只需要選一次。[完整說明 →](codex-cli/README.md)

### Antigravity CLI

```bash
agy plugin install https://github.com/sdsg5bpnl/agent-statusline/tree/main/antigravity-cli
```

在 `agy` 裡啟用，只需要做一次。[完整說明 →](antigravity-cli/README.md)

```text
/statusline ~/.gemini/config/plugins/agent-statusline/statusline.py
```

## 自訂版面

不寫設定檔就用預設版面。要調整時，在對應的位置建立 `statusline.json`：

| Agent | 設定檔 |
| --- | --- |
| Claude Code | `~/.claude/statusline.json` |
| Codex CLI | `~/.codex/statusline.json` |
| Antigravity CLI | `~/.gemini/antigravity-cli/statusline.json` |

例如把專案與狀態放第一列，其他放第二列：

```json
{
  "lines": [
    "{repo} || {status}",
    "{model} {context} {cost} || {5h} {7d}"
  ]
}
```

<img src="assets/custom.svg" width="79%" alt="自訂成兩列的狀態列">

- `lines` 的每個字串是一列，最多五列，空字串是空白列。
- `{名稱}` 是一個區塊，區塊之間自動加上 `│`。
- `||` 左邊的靠左，右邊的靠右。

Codex CLI 0.179.0 實測只顯示第一列，請把常看的欄位放在同一列。

Claude Code 與 Antigravity 版在視窗變窄時，會以區塊為單位換行，不會把數字切成兩半：

<img src="assets/narrow.svg" width="52%" alt="窄視窗中分成三行的狀態列">

## 支援的區塊

| 區塊 | 內容 | Claude Code | Codex CLI | Antigravity CLI |
| --- | --- | :---: | :---: | :---: |
| `{repo}` | 專案路徑、git 分支、未提交標記 `*` | ✓ | ✓ | ✓ |
| `{model}` | 模型與 effort | ✓ | ✓ | ✓ |
| `{context}` | 已用 token、上限與百分比 | ✓ | ✓ | ✓ |
| `{cache}` | prompt cache 剩餘時間 | ✓ | – | – |
| `{cost}` | 本次對話花費 | ✓ | ✓ | ✓ |
| `{status}` | agent 是否正在工作 | ✓ | ✓ | ✓ |
| `{5h}` `{7d}` | 額度用量與重置時間 | ✓ | ✓ | ✓ |
| `{mode}` | Shift+Tab 切換的模式 | – | – | ✓ |
| `{sandbox}` | 終端機 sandbox 是否啟用 | – | – | ✓ |

花費估算是 API 等值金額，不是訂閱方案的實際扣款。CLI 沒有提供的資料顯示 `--`。

## 開發

```text
agent-statusline/
├── claude-code/       # Claude Code mod（TypeScript）
├── codex-cli/         # stdio MCP provider（Python）
├── antigravity-cli/   # statusLine 指令（Python）
├── assets/            # README 圖片，由腳本產生
└── scripts/           # 圖片產生器
```

三個 CLI 的擴充介面不同，因此各自實作，共用的是版面語法與視覺樣式。

```bash
claude plugin test claude-code
python3 -B -m unittest discover -s codex-cli/tests
python3 -B -m unittest discover -s antigravity-cli/tests

python3 -B scripts/render_previews.py   # 改了顯示內容後，重新產生圖片
```

圖片以示範資料執行三個版本的程式產生，視窗外框、輸入列與配色是示意，綠、黃、紅採用各 CLI 自己的顏色（Claude Code 依它的佈景，Codex 與 Antigravity 依終端機的調色盤），因此色調會略有不同。徽章上的版本是開發時使用的 CLI 版本。

### 發布新版

三個版本共用同一個版本號，發布時一起調高，再建立對應的 tag（例如 `v1.0.0`）：

- `claude-code/.claude-plugin/plugin.json`
- `codex-cli/.codex-plugin/plugin.json`，以及 `codex-cli/statusline.py` 的 `serverInfo`
- `antigravity-cli/plugin.json`

## 授權

本專案採用 [MIT](LICENSE) 授權。Codex CLI 版的 `statusline.py` 改寫自 OpenAI Codex 的範例，該範例採用 Apache-2.0，詳見[第三方授權聲明](codex-cli/THIRD_PARTY_NOTICES.md)。
