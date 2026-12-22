#!/usr/bin/env python3
"""用示範資料執行三個版本的渲染程式，把輸出畫成 README 用的 SVG（assets/）。

需要 Python 3.10 以上與 Claude Code（`claude plugin test`）。視窗外框與輸入列是示意，
狀態列的文字、顏色標記與換行來自各版本的程式。
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
COLS = 128

NOW = "2026-12-20T14:00:00+08:00"
RESET_5H = "2026-12-20T18:00:00+08:00"
RESET_7D = "2026-12-25T09:00:00+08:00"

PALETTE = {
    None: "#d7dce5", "dim": "#7f8899", "red": "#ff6b6b", "green": "#4cc38a", "yellow": "#e5b454",
}

# 一列 = [(文字, 顏色, 是否粗體)]
Row = list[tuple[str, "str | None", bool]]


def width(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def row_width(row: Row) -> int:
    return sum(width(t) for t, _, _ in row)


def spread(left: Row, right: Row, cols: int) -> Row:
    pad = cols - row_width(left) - row_width(right)
    return [*left, (" " * max(0, pad), None, False), *right] if right else left


def load(folder: str):
    """載入指定版本的 statusline.py；兩個版本同名，所以用不同的模組名稱。"""
    path = ROOT / folder
    sys.path.insert(0, str(path))
    spec = importlib.util.spec_from_file_location(folder.replace("-", "_"), path / "statusline.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    sys.path.pop(0)
    return module


def flatten(node, color=None, bold=False) -> Row:
    if isinstance(node, str):
        return [(node, color, bold)]
    props = node.get("props", {})
    color = props.get("color") or ("dim" if props.get("dimColor") else color)
    bold = bool(props.get("bold") or props.get("weight") == "bold") or bold
    return [seg for child in node.get("children", []) for seg in flatten(child, color, bold)]


def claude_rows(scenes: dict[str, dict]) -> dict[str, list[Row]]:
    with tempfile.TemporaryDirectory() as tmp:
        mod = Path(tmp) / "mod"
        shutil.copytree(ROOT / "claude-code", mod, ignore=shutil.ignore_patterns("tests"))
        (mod / "tests").mkdir()
        shutil.copy(ROOT / "scripts/capture-claude.test.tsx", mod / "tests")
        (mod / "tests/scenes.ts").write_text("export default " + json.dumps(scenes), encoding="utf-8")
        run = subprocess.run(["claude", "plugin", "test", "."], cwd=mod, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    trees = dict(re.findall(r"^@@(.+?)@@(.+)$", run.stdout, re.M))
    if run.returncode or trees.keys() != scenes.keys():
        sys.exit(run.stdout)
    out = {}
    for name, raw in trees.items():
        rows = []
        for child in json.loads(raw)["children"]:
            if child["type"] == "Box":
                left, right = map(flatten, child["children"])
                rows.append(spread(left, right, scenes[name]["columns"] - 1))
            else:
                rows.append(flatten(child))
        while rows and not "".join(t for t, _, _ in rows[-1]).strip():
            rows.pop()  # 預設版面最後的空白列，圖上不需要
        out[name] = rows
    return out


def codex_rows(repo_dir: Path) -> list[Row]:
    sl = load("codex-cli")
    stamp = lambda s: datetime.fromisoformat(s).timestamp()
    sl.time = type("Clock", (), {
        "time": staticmethod(lambda: stamp(NOW)),
        "localtime": staticmethod(time.localtime), "strftime": staticmethod(time.strftime),
    })
    tree = sl.render({
        "thread": {
            "model": {"display_name": "GPT-6", "reasoning_level": "high"},
            "agent": {"state": "ready"},
            "workspace": {"cwd": str(repo_dir)},
            "usage": {"context": {"used_tokens": 120_000, "context_window_size": 1_000_000},
                      "cost": {"total_cost_usd": 0.42}},
        },
        "account": {"rate_limits": [{
            "limit_id": "codex",
            "primary_limit": {"window_minutes": 300, "used_percent": 3, "resets_at": stamp(RESET_5H)},
            "secondary_limit": {"window_minutes": 10080, "used_percent": 15, "resets_at": stamp(RESET_7D)},
        }]},
    })
    rows = []
    for row in tree["children"]:
        sides: list[Row] = [[], []]
        side = 0
        for child in row["children"]:
            if child["type"] == "spacer":
                side = 1
                continue
            if sides[side]:
                sides[side].append((" ", None, False))
            sides[side] += flatten(child)
        rows.append(spread(*sides, COLS))
    return rows


def antigravity_rows() -> list[Row]:
    sl = load("antigravity-cli")
    bucket = lambda left, reset: {"remaining_fraction": left, "reset_time": reset}
    text = sl.render_statusline(
        {
            "model": {"display_name": "Gemini 4 Neon (Medium)", "id": "Gemini 4 Neon (Medium)", "effort": "medium"},
            "context_window": {"context_window_size": 1_000_000, "used_percentage": 74.0},
            "cost": {"total_usd": 2.18},
            "agent_state": "working",
            "quota": {"gemini-5h": bucket(0.16, RESET_5H), "gemini-weekly": bucket(0.62, RESET_7D)},
            "terminal_width": COLS + 1,
        },
        repo=sl.RepoInfo(project="~/my-project", branch="main", is_dirty=False),
        now=datetime.fromisoformat(NOW).astimezone(timezone.utc),
        local_tz=datetime.fromisoformat(NOW).tzinfo,
    )
    names = {"31": "red", "32": "green", "33": "yellow", "2": "dim"}
    rows = []
    for line in text.split("\n"):
        row: Row = []
        for codes, styled, plain in re.findall(r"\x1b\[([\d;]+)m(.*?)\x1b\[0m|([^\x1b]+)", line):
            parts = codes.split(";")
            color = next((names[c] for c in reversed(parts) if c in names), None)
            row.append((styled or plain, color, "1" in parts))
        rows.append(row)
    return rows


CELL, LINE, PAD, BAR = 7.8, 22, 18, 34


def window(title: str, rows: list[Row], cols: int, y: float) -> tuple[str, float]:
    """畫一個終端機視窗：標題列、示意的輸入列、狀態列。"""
    w = cols * CELL + PAD * 2
    height = BAR + 48 + len(rows) * LINE + 14
    out = [
        f'<g transform="translate(0 {y})">',
        f'<rect x=".5" y=".5" width="{w - 1:.1f}" height="{height - 1}" rx="10" fill="#12161f" stroke="#2c3444"/>',
        *(f'<circle cx="{20 + i * 18}" cy="18" r="5.5" fill="{c}"/>'
          for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840"))),
        f'<text x="{w / 2:.1f}" y="22" text-anchor="middle" fill="#8b95a7" class="t">{escape(title)}</text>',
        f'<path d="M{PAD} {BAR + 6}H{w - PAD:.1f}M{PAD} {BAR + 36}H{w - PAD:.1f}" stroke="#2c3444"/>',
        f'<text x="{PAD}" y="{BAR + 26}" fill="#8b95a7">❯</text>',
        f'<rect x="{PAD + 16}" y="{BAR + 14}" width="8" height="15" fill="#8b95a7"/>',
    ]
    for r, row in enumerate(rows):
        base, col = BAR + 48 + r * LINE + 13, 0
        for text, color, bold in row:
            # 每段依終端機格數定位，字型不同也能對齊；特殊符號單獨定位
            for part in re.findall(r"[ ]+|[│○●⟳≈…]|[^ │○●⟳≈…]+", text):
                n = width(part)
                if part.strip():
                    weight = ' font-weight="700"' if bold else ""
                    fit = f' textLength="{n * CELL:.1f}" lengthAdjust="spacingAndGlyphs"' if n > 1 else ""
                    out.append(f'<text x="{PAD + col * CELL:.1f}" y="{base}" fill="{PALETTE.get(color, color)}"{weight}{fit}>'
                               f"{escape(part)}</text>")
                col += n
    out.append("</g>")
    return "\n".join(out), height


def save(name: str, alt: str, windows: list[tuple[str, list[Row], int]]) -> None:
    body, y = [], 0.0
    for title, rows, cols in windows:
        svg, h = window(title, rows, cols, y)
        body.append(svg)
        y += h + 14
    w, h = max(c for _, _, c in windows) * CELL + PAD * 2, y - 14
    (ASSETS / name).write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.1f} {h:.1f}" width="{w:.0f}" height="{h:.0f}" '
        f'role="img" aria-label="{escape(alt)}">\n'
        "<style>text{font:13px ui-monospace,SFMono-Regular,Menlo,Consolas,'DejaVu Sans Mono',monospace;white-space:pre}"
        ".t{font:12px -apple-system,'Segoe UI',sans-serif}</style>\n" + "\n".join(body) + "\n</svg>\n",
        encoding="utf-8",
    )
    print(f"assets/{name}")


def main() -> None:
    os.environ["TZ"] = "Asia/Taipei"
    time.tzset()
    base = {
        "now": NOW, "model": "claude-opus-5-5", "tokens": 120_000, "cost": 1.23, "cacheMinutes": 42.5,
        "fiveHour": 42, "fiveHourReset": RESET_5H, "sevenDay": 65, "sevenDayReset": RESET_7D, "columns": COLS + 1,
    }
    custom = {"lines": ["{repo} || {status}", "{model} {context} {cost} || {5h} {7d}"]}
    claude = claude_rows({
        "default": base,
        "custom": {**base, "layout": custom, "columns": 101},
        "narrow": {**base, "columns": 65},
        "warning": {**base, "tokens": 880_000, "cost": 9.87, "cacheMinutes": 3.5, "fiveHour": 91, "sevenDay": 78},
    })
    with tempfile.TemporaryDirectory() as home:
        # 給 Codex 版一個真的 git repo，並把家目錄與設定目錄隔離
        os.environ.update(HOME=home, CODEX_HOME=home + "/.codex")
        repo = Path(home) / "my-project"
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        (repo / "README.md").touch()
        codex = codex_rows(repo)
    antigravity = antigravity_rows()

    ASSETS.mkdir(exist_ok=True)
    windows = {
        "claude-code": ("Claude Code", claude["default"], COLS),
        "codex-cli": ("Codex CLI", codex, COLS),
        "antigravity-cli": ("Antigravity CLI", antigravity, COLS),
    }
    save("overview.svg", "Claude Code、Codex CLI 與 Antigravity CLI 的狀態列", list(windows.values()))
    for name, win in windows.items():
        save(f"{name}.svg", f"{win[0]} 的狀態列", [win])
    save("warning.svg", "context、cache 與額度接近上限時變成黃色或紅色", [("接近上限", claude["warning"], COLS)])
    save("custom.svg", "自訂成兩列的版面", [("自訂版面", claude["custom"], 100)])
    save("narrow.svg", "視窗變窄時以區塊為單位換行", [("窄視窗", claude["narrow"], 64)])


if __name__ == "__main__":
    main()
