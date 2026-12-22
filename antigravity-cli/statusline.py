#!/usr/bin/env python3
"""Antigravity CLI (agy) custom status line styled after the Claude Code version (../claude-code)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

# ANSI SGR sequences matching Ink's default terminal palette
RESET = "\x1b[0m"
COLOR_CODES = {
    "red": "31",
    "green": "32",
    "yellow": "33",
}

SEP = " │ "
GAP = 2
MAX_ROWS = 5
DEFAULT_COLS = 80
DEFAULT_LINES = ["{repo} {model} {context} {cost} {status} || {5h} {7d}"]
LAYOUT_REL_PATH = os.path.join(".gemini", "antigravity-cli", "statusline.json")

EFFORT_SUFFIX_RE = re.compile(r"\s*\((Low|Medium|High|Xhigh|Max|Minimal)\)\s*$", re.IGNORECASE)
BLOCK_RE = re.compile(r"\{([^}]*)\}")


@dataclass(frozen=True)
class Seg:
    text: str
    dim: bool = False
    color: str | None = None
    bold: bool = False


@dataclass(frozen=True)
class Block:
    key: str
    segs: tuple[Seg, ...]


@dataclass(frozen=True)
class Row:
    left: tuple[Block, ...]
    right: tuple[Block, ...]


@dataclass(frozen=True)
class Item:
    name: str | None
    prefix: str
    suffix: str


@dataclass(frozen=True)
class RepoInfo:
    project: str
    branch: str | None
    is_dirty: bool


@dataclass(frozen=True)
class ModelPricing:
    """API list pricing in USD per 1M tokens."""

    input_per_m: float
    output_per_m: float
    cache_read_per_m: float
    cache_write_per_m: float


@dataclass(frozen=True)
class PricingRule:
    model_id: str
    keywords: tuple[str, ...]
    pricing: ModelPricing


PRICING_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pricing.json")
_PRICING_CACHE: tuple[PricingRule, ...] | None = None


def load_pricing_rules(path: str = PRICING_PATH) -> tuple[PricingRule, ...]:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return ()
    if not isinstance(data, dict):
        return ()
    raw_models = data.get("models")
    if not isinstance(raw_models, list):
        return ()

    rules: list[PricingRule] = []
    for item in raw_models:
        if not isinstance(item, dict):
            continue
        match = item.get("match")
        if not isinstance(match, list) or not match or not all(isinstance(k, str) and k.strip() for k in match):
            continue
        try:
            pricing = ModelPricing(
                input_per_m=float(item["input_per_m"]),
                output_per_m=float(item["output_per_m"]),
                cache_read_per_m=float(item["cache_read_per_m"]),
                cache_write_per_m=float(item.get("cache_write_per_m", item["input_per_m"])),
            )
        except (KeyError, TypeError, ValueError):
            continue
        rules.append(
            PricingRule(
                model_id=str(item.get("id") or " ".join(match)),
                keywords=tuple(k.strip().lower() for k in match),
                pricing=pricing,
            )
        )
    return tuple(rules)


def _get_pricing_rules() -> tuple[PricingRule, ...]:
    global _PRICING_CACHE
    if _PRICING_CACHE is None:
        _PRICING_CACHE = load_pricing_rules(PRICING_PATH)
    return _PRICING_CACHE


def lookup_pricing(
    model_name: str | None,
    rules: tuple[PricingRule, ...] | None = None,
) -> ModelPricing | None:
    if not model_name or not isinstance(model_name, str):
        return None
    norm = re.sub(r"[-_]+", " ", model_name).lower()
    active_rules = _get_pricing_rules() if rules is None else rules
    for rule in active_rules:
        if all(kw in norm for kw in rule.keywords):
            return rule.pricing
    return None


def _tokens_cost(
    pricing: ModelPricing,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    return (
        input_tokens * pricing.input_per_m
        + output_tokens * pricing.output_per_m
        + cache_read_tokens * pricing.cache_read_per_m
        + cache_write_tokens * pricing.cache_write_per_m
    ) / 1_000_000.0


def resolve_transcript_path(payload: dict[str, Any], home: str = "") -> str | None:
    candidates: list[str] = []
    raw_path = payload.get("transcript_path")
    if isinstance(raw_path, str) and raw_path:
        candidates.append(raw_path)
        alt = raw_path.replace("/.gemini/antigravity/brain/", "/.gemini/antigravity-cli/brain/")
        if alt != raw_path:
            candidates.append(alt)

    conv_id = payload.get("conversation_id") or payload.get("session_id")
    if home and isinstance(conv_id, str) and conv_id:
        candidates.append(
            os.path.join(
                home,
                ".gemini",
                "antigravity-cli",
                "brain",
                conv_id,
                ".system_generated",
                "logs",
                "transcript.jsonl",
            )
        )

    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def estimate_cost_from_transcript(path: str, fallback_model: str | None = None) -> float | None:
    total = 0.0
    matched = False
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if '"input_tokens"' not in line and '"output_tokens"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(entry, dict):
                    continue
                in_tok = entry.get("input_tokens")
                out_tok = entry.get("output_tokens")
                cache_read = entry.get("cache_read_tokens")
                if cache_read is None:
                    cache_read = entry.get("cache_read_input_tokens")
                cache_write = entry.get("cache_creation_input_tokens")
                if not isinstance(in_tok, (int, float)) and not isinstance(out_tok, (int, float)):
                    continue

                pricing = lookup_pricing(entry.get("model") or fallback_model)
                if pricing is None:
                    continue

                total += _tokens_cost(
                    pricing,
                    int(in_tok or 0),
                    int(out_tok or 0),
                    int(cache_read or 0),
                    int(cache_write or 0),
                )
                matched = True
    except OSError:
        return None
    return total if matched else None


def estimate_cost_from_context(payload: dict[str, Any]) -> float | None:
    cw = payload.get("context_window")
    if not isinstance(cw, dict):
        return None
    in_tok = cw.get("total_input_tokens")
    out_tok = cw.get("total_output_tokens")
    if not isinstance(in_tok, (int, float)) and not isinstance(out_tok, (int, float)):
        return None
    in_n = int(in_tok or 0)
    out_n = int(out_tok or 0)
    if in_n <= 0 and out_n <= 0:
        return None
    model_name, _ = parse_model(payload)
    pricing = lookup_pricing(model_name)
    if pricing is None:
        return None
    return _tokens_cost(pricing, in_n, out_n)


def resolve_cost(payload: dict[str, Any], home: str = "") -> tuple[float | None, bool]:
    cost = payload.get("cost")
    if isinstance(cost, dict):
        usd = cost.get("total_usd")
        if isinstance(usd, (int, float)):
            return float(usd), False

    model_name, _ = parse_model(payload)
    transcript = resolve_transcript_path(payload, home=home)
    if transcript is not None:
        est = estimate_cost_from_transcript(transcript, fallback_model=model_name)
        if est is not None:
            return est, True

    est = estimate_cost_from_context(payload)
    if est is not None:
        return est, True
    return None, False


def cell_width(text: str) -> int:
    """Terminal cell width: CJK / full-width characters take 2 cells, others 1."""
    w = 0
    for ch in text:
        c = ord(ch)
        if (
            (0x1100 <= c <= 0x115F)
            or (0x2E80 <= c <= 0xA4CF)
            or (0xAC00 <= c <= 0xD7A3)
            or (0xF900 <= c <= 0xFAFF)
            or (0xFE30 <= c <= 0xFE4F)
            or (0xFF00 <= c <= 0xFF60)
            or (0xFFE0 <= c <= 0xFFE6)
            or (0x20000 <= c <= 0x3FFFD)
        ):
            w += 2
        else:
            w += 1
    return w


def block_width(b: Block) -> int:
    return sum(cell_width(g.text) for g in b.segs)


def line_width(bs: list[Block] | tuple[Block, ...]) -> int:
    if not bs:
        return 0
    return sum(block_width(b) for b in bs) + (len(bs) - 1) * len(SEP)


def truncate_segs(segs: tuple[Seg, ...], max_cols: int) -> tuple[Seg, ...]:
    """Truncate a single block's segments with trailing '…' if wider than max_cols."""
    total = sum(cell_width(g.text) for g in segs)
    if total <= max_cols:
        return segs
    if max_cols <= 1:
        return (Seg("…" if max_cols == 1 else ""),)

    limit = max_cols - 1
    out: list[Seg] = []
    used = 0
    for g in segs:
        buf: list[str] = []
        for ch in g.text:
            cw = cell_width(ch)
            if used + cw > limit:
                if buf:
                    out.append(Seg("".join(buf), dim=g.dim, color=g.color, bold=g.bold))
                out.append(Seg("…", dim=g.dim, color=g.color, bold=g.bold))
                return tuple(out)
            buf.append(ch)
            used += cw
        if buf:
            out.append(Seg("".join(buf), dim=g.dim, color=g.color, bold=g.bold))
    out.append(Seg("…"))
    return tuple(out)


def render_seg(g: Seg) -> str:
    if not g.text:
        return ""
    codes: list[str] = []
    if g.bold:
        codes.append("1")
    if g.dim:
        codes.append("2")
    if g.color and g.color in COLOR_CODES:
        codes.append(COLOR_CODES[g.color])
    if not codes:
        return g.text
    return f"\x1b[{';'.join(codes)}m{g.text}{RESET}"


def render_blocks(bs: tuple[Block, ...], max_cols: int) -> str:
    parts: list[str] = []
    for i, b in enumerate(bs):
        if i > 0:
            parts.append(render_seg(Seg(SEP, dim=True)))
        segs = truncate_segs(b.segs, max_cols) if len(bs) == 1 else b.segs
        parts.append("".join(render_seg(g) for g in segs))
    return "".join(parts)


def pack(bs: list[Block], cols: int) -> list[list[Block]]:
    lines: list[list[Block]] = []
    cur: list[Block] = []
    for b in bs:
        if cur and line_width([*cur, b]) > cols:
            lines.append(cur)
            cur = []
        cur.append(b)
    if cur:
        lines.append(cur)
    return lines


def layout(left: list[Block], right: list[Block], cols: int) -> list[Row]:
    l_rows = pack(left, cols)
    right_w = line_width(right)
    last = l_rows[-1] if l_rows else []
    if right and line_width(last) + (GAP if last else 0) + right_w <= cols:
        rows = [Row(tuple(r), ()) for r in l_rows[:-1]]
        rows.append(Row(tuple(last), tuple(right)))
        return rows
    if not right:
        return [Row(tuple(r), ()) for r in l_rows]
    rows = [Row(tuple(r), ()) for r in l_rows]
    rows.extend(Row((), tuple(r)) for r in pack(right, cols))
    return rows


def render_row(row: Row, cols: int) -> str:
    left_str = render_blocks(row.left, cols)
    right_str = render_blocks(row.right, cols)
    if not row.right:
        return left_str
    left_w = min(cols, line_width(row.left)) if row.left else 0
    right_w = min(cols, line_width(row.right))
    pad = max(0, cols - left_w - right_w)
    return f"{left_str}{' ' * pad}{right_str}"


def fmt_tokens(n: int | float) -> str:
    if n >= 1_000_000:
        v = round(n / 1_000_000, 1)
        return f"{int(v) if v.is_integer() else v}M"
    if n >= 1000:
        return f"{round(n / 1000)}k"
    return str(int(round(n)))


def fmt_money(usd: float) -> str:
    return f"${usd:.2f}"


def level_color(pct: float) -> str:
    if pct >= 80:
        return "red"
    if pct >= 50:
        return "yellow"
    return "green"


def parse_iso_time(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def fmt_reset_text(kind: str, reset_dt: datetime | None, local_tz: Any = None) -> str:
    if reset_dt is None:
        return ""
    local_dt = reset_dt.astimezone(local_tz) if local_tz is not None else reset_dt.astimezone()
    hm = local_dt.strftime("%H:%M")
    if kind == "5h":
        return hm
    return f"{local_dt.strftime('%m/%d')} {hm}"


def shorten_home(path: str, home: str) -> str:
    clean_home = home.rstrip("/")
    if clean_home and (path == clean_home or path.startswith(clean_home + "/")):
        return "~" + path[len(clean_home) :]
    return path


def read_repo(payload: dict[str, Any], home: str) -> RepoInfo | None:
    ws = payload.get("workspace") or {}
    root = ws.get("project_dir") or ws.get("current_dir") or payload.get("cwd")
    if not root or not isinstance(root, str):
        return None

    project = shorten_home(root, home)
    vcs = payload.get("vcs")
    if isinstance(vcs, dict) and vcs.get("type") and vcs.get("type") != "git":
        return RepoInfo(project=project, branch=None, is_dirty=False)

    try:
        res = subprocess.run(
            ["git", "--no-optional-locks", "status", "--porcelain=v1", "--branch"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if res.returncode != 0:
            return RepoInfo(project=project, branch=None, is_dirty=False)
        lines = res.stdout.splitlines()
        head = lines[0] if lines else ""
        rest = lines[1:]
        m = re.match(r"^## (?:No commits yet on )?(.+?)(?:\.\.\.|$| \[)", head)
        branch = m.group(1) if m else None
        if branch == "HEAD (no branch)":
            branch = "HEAD"
        is_dirty = any(line.strip() != "" for line in rest)
        return RepoInfo(project=project, branch=branch, is_dirty=is_dirty)
    except (OSError, subprocess.SubprocessError):
        return RepoInfo(project=project, branch=None, is_dirty=False)


def parse_model(payload: dict[str, Any]) -> tuple[str | None, str | None]:
    model = payload.get("model")
    if not isinstance(model, dict):
        return None, None
    raw_name = model.get("display_name") or model.get("id")
    if not raw_name or not isinstance(raw_name, str):
        return None, None

    effort = model.get("effort")
    m = EFFORT_SUFFIX_RE.search(raw_name)
    if m:
        if not effort:
            effort = m.group(1)
        clean_name = EFFORT_SUFFIX_RE.sub("", raw_name).strip()
    else:
        clean_name = raw_name.strip()

    effort_str = str(effort).strip().lower() if effort else None
    return clean_name or None, effort_str or None


def quota_prefix(payload: dict[str, Any]) -> str:
    model = payload.get("model")
    if isinstance(model, dict):
        name = str(model.get("display_name") or model.get("id") or "")
        if name and not re.match(r"^gemini", name, re.IGNORECASE):
            return "3p"
    return "gemini"


def read_quota_bucket(
    payload: dict[str, Any], kind: str, now: datetime
) -> tuple[float, datetime | None] | None:
    quota = payload.get("quota")
    if not isinstance(quota, dict):
        return None
    prefix = quota_prefix(payload)
    key = f"{prefix}-5h" if kind == "5h" else f"{prefix}-weekly"
    entry = quota.get(key)
    if not isinstance(entry, dict) or entry.get("disabled"):
        return None

    rem = entry.get("remaining_fraction")
    if not isinstance(rem, (int, float)):
        return None

    reset_dt = parse_iso_time(entry.get("reset_time"))
    if reset_dt is not None and reset_dt <= now:
        return None

    pct_used = max(0.0, min(100.0, (1.0 - float(rem)) * 100.0))
    return pct_used, reset_dt


def parse_layout_file(text: str | None) -> tuple[list[str] | None, str | None]:
    if text is None:
        return None, None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None, "statusline.json：不是合法的 JSON"
    if not isinstance(data, dict):
        return None, "statusline.json：最外層必須是 JSON 物件"
    if "lines" not in data:
        return None, None
    lines = data["lines"]
    if isinstance(lines, list) and all(isinstance(x, str) for x in lines):
        return lines, None
    return None, "statusline.json：lines 必須是字串陣列"


def parse_side(text: str) -> list[Item]:
    items: list[Item] = []
    last = 0
    for m in BLOCK_RE.finditer(text):
        prefix = text[last : m.start()].lstrip()
        items.append(Item(name=m.group(1).strip(), prefix=prefix if prefix.strip() else "", suffix=""))
        last = m.end()
    tail = text[last:].rstrip()
    if tail.strip():
        if items:
            prev = items[-1]
            items[-1] = Item(name=prev.name, prefix=prev.prefix, suffix=tail)
        else:
            items.append(Item(name=None, prefix=tail.strip(), suffix=""))
    return items


def parse_line(template: str) -> tuple[list[Item], list[Item]] | None:
    if template.strip() == "":
        return None
    if "||" not in template:
        return parse_side(template), []
    left_s, right_s = template.split("||", 1)
    return parse_side(left_s), parse_side(right_s)


def build_block(
    name: str,
    payload: dict[str, Any],
    repo: RepoInfo | None,
    now: datetime,
    local_tz: Any = None,
    home: str = "",
) -> Block | None:
    if name == "repo":
        if repo is None:
            return None
        segs: list[Seg] = [Seg(repo.project)]
        if repo.branch:
            segs.append(Seg(f" ({repo.branch}"))
            if repo.is_dirty:
                segs.append(Seg("*", color="yellow"))
            segs.append(Seg(")"))
        return Block(name, tuple(segs))

    if name == "model":
        m_name, effort = parse_model(payload)
        segs = [Seg(m_name if m_name else "--")]
        if effort:
            segs.append(Seg(f" ({effort})", dim=True))
        return Block(name, tuple(segs))

    if name == "context":
        cw = payload.get("context_window") or {}
        window = cw.get("context_window_size")
        window = int(window) if isinstance(window, (int, float)) and window > 0 else None

        used_pct = cw.get("used_percentage")
        pct: int | None = None
        tokens: int | None = None

        if isinstance(used_pct, (int, float)):
            pct = round(used_pct)
            if window:
                tokens = round((used_pct / 100.0) * window)
        else:
            cur = cw.get("current_usage")
            if isinstance(cur, dict):
                tok = (
                    int(cur.get("input_tokens") or 0)
                    + int(cur.get("cache_creation_input_tokens") or 0)
                    + int(cur.get("cache_read_input_tokens") or 0)
                )
                if tok > 0:
                    tokens = tok
                    if window:
                        pct = round((tokens / window) * 100)

        segs = [
            Seg("--" if tokens is None else fmt_tokens(tokens)),
            Seg(f" / {fmt_tokens(window) if window else '--'}", dim=True),
        ]
        if pct is not None:
            if pct >= 85:
                segs.append(Seg(f" {pct}%", color="red"))
            elif pct >= 70:
                segs.append(Seg(f" {pct}%", color="yellow"))
            else:
                segs.append(Seg(f" {pct}%", dim=True))
        return Block(name, tuple(segs))

    if name == "cost":
        usd, is_estimated = resolve_cost(payload, home=home)
        if isinstance(usd, (int, float)):
            val = f"{'≈' if is_estimated else ''}{fmt_money(usd)}"
        else:
            val = "--"
        return Block(name, (Seg("cost ", dim=True), Seg(val)))

    if name == "status":
        state = str(payload.get("agent_state") or "idle").lower()
        if payload.get("tool_confirmation_pending"):
            return Block(name, (Seg("● confirm", color="yellow", bold=True),))
        if state == "idle":
            return Block(name, (Seg("○ idle", color="green"),))
        if state in ("working", "initializing"):
            return Block(name, (Seg("● thinking", color="yellow", bold=True),))
        if state == "tool_use":
            return Block(name, (Seg("● tool", color="yellow", bold=True),))
        if state == "reviewing":
            return Block(name, (Seg("● review", color="yellow", bold=True),))
        if state == "authenticating":
            return Block(name, (Seg("● auth", color="yellow", bold=True),))
        if state == "error":
            return Block(name, (Seg("● error", color="red", bold=True),))
        return Block(name, (Seg(f"● {state}", color="yellow", bold=True),))

    if name in ("5h", "7d"):
        bucket = read_quota_bucket(payload, name, now)
        if bucket is None:
            return Block(name, (Seg(f"{name} --", dim=True),))
        pct_used, reset_dt = bucket
        reset_str = fmt_reset_text(name, reset_dt, local_tz=local_tz)
        segs = [
            Seg(f"{name} ", dim=True),
            Seg(f"{round(pct_used)}%", color=level_color(pct_used)),
        ]
        if reset_str:
            segs.append(Seg(f" ⟳ {reset_str}", dim=True))
        return Block(name, tuple(segs))

    if name == "mode":
        mode = payload.get("cycle_mode")
        if not mode or not isinstance(mode, str):
            return None
        return Block(name, (Seg(mode, color="yellow"),))

    if name == "sandbox":
        sb = payload.get("sandbox")
        if not isinstance(sb, dict) or not sb.get("enabled"):
            return None
        return Block(name, (Seg("sandbox", dim=True),))

    return Block(name, (Seg(f"{{{name}}}?", color="red"),))


def build_side_blocks(
    items: list[Item],
    payload: dict[str, Any],
    repo: RepoInfo | None,
    now: datetime,
    local_tz: Any = None,
    home: str = "",
) -> list[Block]:
    out: list[Block] = []
    for i, it in enumerate(items):
        key = str(i)
        if it.name is None:
            out.append(Block(key, (Seg(it.prefix),)))
            continue
        b = build_block(it.name, payload, repo, now, local_tz=local_tz, home=home)
        if b is None:
            continue
        segs: list[Seg] = []
        if it.prefix:
            segs.append(Seg(it.prefix))
        segs.extend(b.segs)
        if it.suffix:
            segs.append(Seg(it.suffix))
        out.append(Block(key, tuple(segs)))
    return out


def render_statusline(
    payload: dict[str, Any],
    *,
    layout_text: str | None = None,
    repo: RepoInfo | None = None,
    now: datetime | None = None,
    local_tz: Any = None,
    home: str = "",
) -> str:
    now = now or datetime.now(timezone.utc)
    term_width = payload.get("terminal_width")
    cols = max(1, int(term_width) - 1) if isinstance(term_width, (int, float)) and term_width > 1 else DEFAULT_COLS

    parsed_lines, error = parse_layout_file(layout_text)
    templates = parsed_lines if parsed_lines is not None else DEFAULT_LINES

    rows: list[Row | None] = []
    if error:
        rows.append(Row((Block("error", (Seg(error, color="red"),)),), ()))

    for tmpl in templates:
        parsed = parse_line(tmpl)
        if parsed is None:
            rows.append(None)
        else:
            left_items, right_items = parsed
            left_blocks = build_side_blocks(left_items, payload, repo, now, local_tz=local_tz, home=home)
            right_blocks = build_side_blocks(right_items, payload, repo, now, local_tz=local_tz, home=home)
            rows.extend(layout(left_blocks, right_blocks, cols))

    drawn = [
        " " if r is None else render_row(r, cols)
        for r in rows[:MAX_ROWS]
    ]
    return "\n".join(drawn)


def main() -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except json.JSONDecodeError:
        payload = {}

    home = os.environ.get("HOME", "")
    layout_text: str | None = None
    if home:
        layout_path = os.path.join(home, LAYOUT_REL_PATH)
        if os.path.isfile(layout_path):
            try:
                with open(layout_path, encoding="utf-8") as f:
                    layout_text = f.read()
            except OSError:
                layout_text = None

    repo = read_repo(payload, home)
    output = render_statusline(payload, layout_text=layout_text, repo=repo, home=home)
    sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
