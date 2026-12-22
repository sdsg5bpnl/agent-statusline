import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import statusline as sl


def flat(node):
    if isinstance(node, str):
        return node
    return "".join(map(flat, node.get("children", [])))


def colors(node, color=None):
    """各段文字與實際套用的顏色；子節點沒指定時沿用上層。"""
    if isinstance(node, str):
        return [(node, color)] if node else []
    color = node.get("props", {}).get("color") or color
    return [seg for child in node.get("children", []) for seg in colors(child, color)]


class Footer(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.config = self.home / "statusline.json"
        env = patch.dict(os.environ, CODEX_HOME=temp.name)
        env.start()
        self.addCleanup(env.stop)

    def test_stdio(self):
        thread = {
            "model": {"display_name": "Codex", "reasoning_level": "high"},
            "agent": {"state": "ready"},
            "usage": {
                "context": {"used_tokens": 140000, "context_window_size": 200000},
                "cost": {"total_cost_usd": 0.42},
            },
        }

        def read(data):
            return {"uri": sl.URI, "_meta": {"com.openai/codex-statusline-state": data}}

        requests = [
            ("initialize", {}), ("tools/list", {}), ("resources/read", read({"thread": thread})),
            ("resources/read", read({})), ("resources/read", {"uri": "invalid"}),
            ("invalid", {}), ("ping", {}),
        ]
        payload = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": method,
                                      "params": params}) + "\n"
                          for i, (method, params) in enumerate(requests))
        run = subprocess.run([sys.executable, sl.__file__], input=payload,
                             text=True, capture_output=True, check=True, timeout=5)
        replies = list(map(json.loads, run.stdout.splitlines()))
        self.assertEqual([r["id"] for r in replies], list(range(len(requests))))
        self.assertEqual(replies[0]["result"]["serverInfo"]["name"], "agent-statusline")
        tool = replies[1]["result"]["tools"][0]
        self.assertEqual(tool["_meta"]["openai/ui"]["entrypoints"],
                         [{"type": "statusline", "resourceUri": sl.URI}])
        tree = json.loads(replies[2]["result"]["contents"][0]["text"])
        row = tree["children"][0]
        self.assertEqual(row["props"], {"gap": 1, "rowGap": 0, "wrap": "wrap"})
        self.assertEqual(row["children"][4], {"type": "spacer"})
        self.assertEqual([flat(b) for b in row["children"]],
                         ["Codex (high)", "│ 140k / 200k 70%", "│ cost $0.42",
                          "│ ○ idle", "", "5h --", "│ 7d --"])
        self.assertNotIn("Codex (high)", replies[3]["result"]["contents"][0]["text"])
        self.assertEqual(replies[4]["error"]["code"], -32602)
        self.assertEqual(replies[5]["error"]["code"], -32601)
        self.assertEqual(replies[6]["result"], {})

    def test_colors(self):
        cwd = str(self.home)
        subprocess.run(["git", "init", "-q", "-b", "topic", cwd], check=True)
        self.config.write_text('{"lines": ["{repo} {model} {context} {cost} || {5h}"]}')
        tree = sl.render({"thread": {
            "workspace": {"cwd": cwd},
            "model": {"id": "gpt", "reasoning_level": "high"},
            "usage": {"context": {"used_tokens": 10, "context_window_size": 100},
                      "cost": {"total_cost_usd": 1}},
        }})
        muted = "#808080"
        self.assertEqual(colors(tree), [
            (cwd + " (topic", None), ("*", "yellow"), (")", None),
            ("│ ", muted), ("gpt", None), (" (high)", muted),
            ("│ ", muted), ("10", None), (" / 100 10%", muted),
            ("│ cost ", muted), ("$1.00", None),
            ("5h --", muted),
        ])

    def test_five_full_rows_fit_node_limit(self):
        cwd = str(self.home)
        subprocess.run(["git", "init", "-q", "-b", "topic", cwd], check=True)
        self.config.write_text(json.dumps({"lines": sl.DEFAULT * 5}))
        limit = {"used_percent": 3, "resets_at": 4_000_000_000}
        tree = sl.render({
            "thread": {
                "workspace": {"cwd": cwd}, "agent": {"state": "ready"},
                "model": {"id": "gpt", "reasoning_level": "high"},
                "usage": {"context": {"used_tokens": 10, "context_window_size": 100},
                          "cost": {"total_cost_usd": 1}},
            },
            "account": {"rate_limits": [{
                "limit_id": "codex",
                "primary_limit": {"window_minutes": 300, **limit},
                "secondary_limit": {"window_minutes": 10080, **limit},
            }]},
        })
        self.assertEqual(len(tree["children"]), 5)

    def test_windows(self):
        future = 2_000_000_000
        group = {"limit_id": "codex",
                 "primary_limit": {"window_minutes": 10080, "used_percent": 105},
                 "secondary_limit": {"window_minutes": 300, "used_percent": 50,
                                     "resets_at": future}}
        with patch.object(time, "time", return_value=future - 1):
            limits = sl.quotas([{"limit_id": "other"}, group])
            self.assertEqual(flat(sl.text(*limits["5h"])),
                             "5h 50% ⟳ " + time.strftime("%H:%M", time.localtime(future)))
            self.assertEqual(limits["5h"][1]["props"]["color"], "yellow")
            self.assertEqual(limits["7d"][1]["props"]["color"], "red")
            self.assertEqual(flat(sl.text(*limits["7d"])), "7d 105%")
        with patch.object(time, "time", return_value=future):
            self.assertEqual(flat(sl.text(*sl.quotas([group])["5h"])), "5h --")
        group["limit_id"] = "other"
        self.assertEqual(sl.quotas([{}, group]), sl.quotas([]))
        self.assertEqual(sl.quotas([{"primary_limit": {"used_percent": 1}}]), sl.quotas([]))

    def test_layout(self):
        self.config.write_text('{"lines":["", "repo {repo} 模型 {model}! || {oops}"]}')
        rows = sl.render({"thread": {"model": {"id": "gpt"}}})["children"]
        self.assertEqual(flat(rows[0]), " ")
        self.assertEqual(flat(rows[1]), "模型 gpt!{oops}?")
        self.assertEqual(rows[1]["children"][0]["props"]["maxLines"], 1)
        self.config.write_text('{"lines":[]}')
        self.assertIsNone(sl.render({}))
        for invalid in ("[", '{"lines": [1]}', "[]"):
            self.config.write_text(invalid)
            tree = sl.render({})
            self.assertEqual(tree["children"][0]["props"]["color"], "red")
            self.assertIn("cost --", flat(tree))
        for large in ("{cost}" * 100, "超" * 6000):
            self.config.write_text(json.dumps({"lines": [large]}, ensure_ascii=False))
            self.assertIn("版面過大", flat(sl.render({})))

    def test_git(self):
        cwd = str(self.home)
        self.assertEqual(flat(sl.text(*sl.repo(cwd))), cwd)
        subprocess.run(["git", "init", "-q", "-b", "topic", cwd], check=True)
        self.assertEqual(flat(sl.text(*sl.repo(cwd))), cwd + " (topic)")
        self.config.touch()
        self.assertEqual(flat(sl.text(*sl.repo(cwd))), cwd + " (topic*)")
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 1)):
            self.assertEqual(flat(sl.text(*sl.repo(cwd))), cwd)
