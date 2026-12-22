# Modified from the create-statusline sample in OpenAI Codex.
# Copyright 2025 OpenAI. Licensed under the Apache License, Version 2.0.
# See THIRD_PARTY_NOTICES.md for the source and full license text.
"""A Codex statusline provider using newline-delimited MCP over stdio."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from cost import cost_label


URI = "ui://agent-statusline/footer"
TOOL = {
    "name": "statusline",
    "title": "Agent Statusline",
    "description": "Show the current model and agent state in the Codex footer.",
    "inputSchema": {"type": "object", "properties": {}},
    "_meta": {
        "openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": URI}]}
    },
}


DEFAULT = ["{repo} {model} {context} {cost} {status} || {5h} {7d}"]
BLOCK = re.compile(r"\{([^{}]+)\}")
# Codex text has no dim style; mid gray stays readable on dark and light backgrounds.
MUTED = "#808080"


def text(*children, **props):
    return {"type": "text", "props": props, "children": list(children)}


def muted(value):
    return text(value, color=MUTED)


def repo(cwd):
    if not cwd:
        return []
    home = str(Path.home())
    path = "~" + cwd[len(home):] if cwd == home or cwd.startswith(home + "/") else cwd
    parts = [path]
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
             "status", "--porcelain=v2", "--branch", "--no-ahead-behind"],
            cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=1.5, check=True, encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return parts
    lines = result.stdout.splitlines()
    branch = next((s[14:] for s in lines if s.startswith("# branch.head ")), "")
    if branch:
        parts.append(" (" + ("HEAD" if branch == "(detached)" else branch))
        if any(line and not line.startswith("# ") for line in lines):
            parts.append(text("*", color="yellow"))
        parts.append(")")
    return parts


def tokens(value):
    if value is None:
        return "--"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.3g}M"
    if value >= 1000:
        return f"{value / 1000:.0f}k"
    return str(value)


def context(data):
    used = data.get("used_tokens")
    size = data.get("context_window_size")
    pct = data.get("used_percentage")
    if pct is None and size and used is not None:
        pct = used * 100 / size
    parts = [tokens(used), muted(f" / {tokens(size)}")]
    if pct is not None:
        color = "red" if pct >= 85 else "yellow" if pct >= 70 else MUTED
        parts.append(text(f" {pct:.0f}%", color=color))
    return parts


def quotas(limits):
    group = next((g for g in limits if g.get("limit_id") == "codex"), None)
    if group is None:
        group = limits[0] if len(limits) == 1 else {}
    fields = {"5h": [muted("5h --")], "7d": [muted("7d --")]}
    for key in ("primary_limit", "secondary_limit"):
        window = group.get(key) or {}
        name = {300: "5h", 10080: "7d"}.get(window.get("window_minutes"))
        pct = window.get("used_percent")
        reset = window.get("resets_at")
        if not name or pct is None or (reset is not None and reset <= time.time()):
            continue
        color = "red" if pct >= 80 else "yellow" if pct >= 50 else "green"
        parts = [muted(name + " "), text(f"{pct:.0f}%", color=color)]
        if reset:
            fmt = "%H:%M" if name == "5h" else "%m/%d %H:%M"
            parts.append(muted(" ⟳ " + time.strftime(fmt, time.localtime(reset))))
        fields[name] = parts
    return fields


def fields_for(state, lines):
    thread = state.get("thread", {})
    model = thread.get("model", {})
    name = model.get("display_name") or model.get("id")
    effort = model.get("reasoning_level")
    usage = thread.get("usage", {})
    agent = thread.get("agent", {}).get("state")
    status = text("○ idle", color="green") if agent == "ready" else (
        text("● " + agent, color="yellow", weight="bold") if agent else "--"
    )
    fields = {
        "model": [name or "--",
                  muted(f" ({effort})") if effort else ""],
        "context": context(usage.get("context", {})),
        "status": [status],
        **quotas(state.get("account", {}).get("rate_limits", [])),
    }
    requested = {key.strip() for line in lines for key in BLOCK.findall(line)}
    if "cost" in requested:
        label, _, amount = cost_label(thread).partition(" ")
        fields["cost"] = [muted(label + " "), amount]
    if "repo" in requested:
        fields["repo"] = repo(thread.get("workspace", {}).get("cwd"))
    return fields


def layout():
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        with (home / "statusline.json").open(encoding="utf-8") as file:
            data = json.loads(file.read(16385))
        lines = data.get("lines", DEFAULT) if isinstance(data, dict) else None
        if isinstance(lines, list) and all(isinstance(line, str) for line in lines):
            return lines[:5], None
    except FileNotFoundError:
        return DEFAULT, None
    except (OSError, ValueError, RecursionError):
        pass
    return DEFAULT, text("statusline.json：請檢查檔案與 lines 字串陣列", color="red")


def merge(parts):
    """Join neighbours of the same color; Codex caps a tree at 256 nodes."""
    merged = []
    for part in filter(None, parts):
        last = merged[-1] if merged else None
        if (isinstance(part, dict) and isinstance(last, dict)
                and part["props"] == last["props"]):
            merged[-1] = text(flat(last) + flat(part), **part["props"])
        elif isinstance(part, str) and isinstance(last, str):
            merged[-1] = last + part
        else:
            merged.append(part)
    return merged


def flat(node):
    return node if isinstance(node, str) else "".join(map(flat, node["children"]))


def side(template, fields):
    pieces = BLOCK.split(template.strip())
    if len(pieces) == 1:
        return [text(pieces[0], maxLines=1)] if pieces[0] else []
    blocks = []
    for index in range(1, len(pieces), 2):
        name = pieces[index].strip()
        parts = fields.get(name, [text("{" + name + "}?", color="red")])
        if not parts:
            continue
        children = [muted("│ ")] if blocks else []
        if prefix := pieces[index - 1].lstrip():
            children.append(prefix)
        children.extend(parts)
        if index == len(pieces) - 2 and pieces[-1]:
            children.append(pieces[-1])
        blocks.append(text(*merge(children), maxLines=1))
    return blocks


def node_count(node):
    if isinstance(node, str):
        return 1
    return 1 + sum(node_count(child) for child in node.get("children", []))


def render(state):
    lines, warning = layout()
    fields = fields_for(state, lines)
    rows = [warning] if warning else []
    for line in lines:
        left, _, right = line.partition("||")
        children = side(left, fields)
        if tail := side(right, fields):
            children.extend([{"type": "spacer"}, *tail])
        if children:
            rows.append({"type": "row", "props": {"gap": 1, "rowGap": 0, "wrap": "wrap"},
                         "children": children})
        elif not line.strip():
            rows.append(text(" ", preserveWhitespace=True))
    if not rows:
        return None
    tree = {"type": "col", "props": {"gap": 0}, "children": rows}
    # Bound the whole tree to the client's leaf-text budget, even for repeated fields.
    if node_count(tree) > 256 or len(json.dumps(tree, ensure_ascii=False).encode()) > 16384:
        return text("statusline.json：版面過大，請減少區塊或文字", color="red")
    return tree


def respond(method, params):
    if method == "initialize":
        return {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {"name": "agent-statusline", "version": "1.0.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call":
        if params.get("name") != TOOL["name"]:
            raise ValueError("Unknown tool name")
        return {
            "content": [{"type": "text", "text": f"The statusline resource is {URI}."}]
        }
    if method == "resources/list":
        return {
            "resources": [
                {"name": "footer", "uri": URI, "mimeType": "application/json"}
            ]
        }
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read":
        if params.get("uri") != URI:
            raise ValueError("Unknown resource URI")
        state = params.get("_meta", {}).get("com.openai/codex-statusline-state", {})
        return {
            "contents": [
                {
                    "uri": URI,
                    "mimeType": "application/json",
                    "text": json.dumps(render(state), ensure_ascii=False),
                }
            ]
        }
    raise KeyError(method)


def main():
    for line in sys.stdin.buffer:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or not isinstance(
                request.get("method"), str
            ):
                reply["error"] = {"code": -32600, "message": "Invalid request"}
            elif "id" not in request:
                continue
            else:
                reply["id"] = request["id"]
                reply["result"] = respond(request["method"], request.get("params", {}))
        except json.JSONDecodeError:
            reply["error"] = {"code": -32700, "message": "Parse error"}
        except KeyError:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        except (TypeError, ValueError, AttributeError, OverflowError, OSError):
            reply["error"] = {"code": -32602, "message": "Invalid parameters"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
