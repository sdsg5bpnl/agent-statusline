from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cost

THREAD = "01a00000-0000-7000-8000-000000000001"
OTHER = "01a00000-0000-7000-8000-000000000002"
ASTRA = "gpt-6.3-astra"


def record(key, model=ASTRA, thread=THREAD):
    return {"type": "token_usage_record", "payload": {
        "response_id": key, "thread_id": thread, "model": model,
        "usage": {"input_tokens": 100000, "cached_input_tokens": 50000,
                  "cache_write_input_tokens": 0, "output_tokens": 10000,
                  "reasoning_output_tokens": 5000},
    }}


class Cost(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, CODEX_HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        self.path = Path(tmp.name) / "sessions/2026/12/20" / f"rollout-test-{THREAD}.jsonl"
        self.path.parent.mkdir(parents=True)
        self.thread = {"id": THREAD, "model": {"id": ASTRA}, "usage": {"total": {
            "total_input_tokens": 100000, "cache_read_input_tokens": 50000,
            "cache_write_input_tokens": 0, "other_input_tokens": 50000,
            "output_tokens": 10000}}}

    def append(self, *events):
        with self.path.open("a") as stream:
            for event in events:
                print(json.dumps(event), file=stream)

    def test_native_zero_snapshot_and_missing(self):
        self.thread["usage"]["cost"] = {"total_cost_usd": 0}
        self.assertEqual(cost.cost_label(self.thread), "cost $0.00")
        self.thread["usage"].pop("cost")
        self.assertEqual(cost.cost_label(self.thread), "cost ≈$0.82")
        self.thread["model"]["service_tier"] = "fast"
        self.assertEqual(cost.cost_label(self.thread), "cost ≈$1.64")
        self.thread["usage"]["total"].update(total_input_tokens=400000, other_input_tokens=350000)
        self.assertEqual(cost.cost_label(self.thread), "cost ≈$6.44")
        self.thread["usage"]["total"]["cache_read_input_tokens"] = 400001
        self.assertEqual(cost.cost_label(self.thread), "cost --")
        self.assertEqual(cost.cost_label({}), "cost --")

    def test_long_threshold_and_cache(self):
        usage = dict(input_tokens=272000, cached_input_tokens=50000,
                     cache_write_input_tokens=22000, output_tokens=10000)
        self.assertEqual(cost.estimate(ASTRA, "default", usage), Decimal("2.24"))
        usage["input_tokens"] += 1
        self.assertEqual(cost.estimate(ASTRA, "priority", usage), Decimal("8.560032"))

    def test_append_switch_and_duplicate(self):
        self.append(record("a"), record("a"), record("sibling", thread=OTHER))
        self.assertEqual(cost.cost_label(self.thread), "cost ≈$0.82")
        self.append({"type": "event_msg", "payload": {"type": "thread_settings_applied",
                     "thread_settings": {"service_tier": "fast"}}}, record("b", "gpt-6.2-sol"))
        self.assertEqual(cost.cost_label(self.thread), "cost ≈$1.23")
        self.assertEqual(cost.cost_label({"id": OTHER}), "cost --")
        self.assertEqual(cost.cost_label(self.thread), "cost ≈$1.23")
        self.append(record("c", "unknown"))
        self.assertEqual(cost.cost_label(self.thread), "cost --")

    def test_restart_with_same_id(self):
        self.append(record("a"), record("b"))
        params = {"uri": "ui://agent-statusline/footer", "_meta": {
            "com.openai/codex-statusline-state": {"thread": self.thread}}}
        request = {"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": params}
        provider = Path(cost.__file__).with_name("statusline.py")
        for _ in range(2):
            result = subprocess.run([sys.executable, "-B", str(provider)],
                                    input=json.dumps(request) + "\n", capture_output=True,
                                    text=True, check=True, timeout=5)
            tree = json.loads(result.stdout)["result"]["contents"][0]["text"]
            self.assertIn('"≈$1.64"', tree)

    def test_partial_line_truncation_and_gap(self):
        self.append(record("a"))
        with self.path.open("a") as stream:
            stream.write(json.dumps(record("b")))
        self.assertEqual(cost.cost_label(self.thread), "cost ≈$0.82")
        with self.path.open("a") as stream:
            stream.write("\n")
        self.assertEqual(cost.cost_label(self.thread), "cost ≈$1.64")
        self.path.write_text("")
        event = record("c")
        event["payload"]["thread_token_usage"] = {"total_tokens": 330000}
        self.append(event)
        self.assertEqual(cost.cost_label(self.thread), "cost --")
