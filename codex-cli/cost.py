"""Estimate API-equivalent USD from Codex CLI 0.179 thread usage."""
from decimal import Decimal
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import time


@lru_cache(maxsize=1)
def prices():
    path = Path(__file__).with_name("pricing.json")
    return json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)


def estimate(model, tier, usage, *, aggregate=False):
    rates = prices()["usd_per_million"][model]
    long = prices()["long_context"]
    factor = 1
    if tier in ("fast", "priority"):
        factor = rates["fast"]
    elif tier not in (None, "default", "standard", "auto"):
        raise ValueError("Unknown service tier")

    if aggregate:
        total = usage["total_input_tokens"]
        read = usage["cache_read_input_tokens"]
    else:
        total = usage["input_tokens"]
        read = usage["cached_input_tokens"]
    write = usage.get("cache_write_input_tokens", 0)
    output = usage["output_tokens"]
    if any(type(n) is not int or n < 0 for n in (total, read, write, output)):
        raise ValueError("Invalid token counts")
    other = total - read - write
    if other < 0 or (aggregate and usage.get("other_input_tokens", other) != other):
        raise ValueError("Inconsistent input token counts")

    inputs = other * rates["input"] + read * rates["read"] + write * rates["write"]
    outputs = output * rates["output"]
    # A thread total cannot establish the size of any individual request.
    if not aggregate and total > long["above_input_tokens"]:
        inputs *= long["input_multiplier"]
        outputs *= long["output_multiplier"]
    return Decimal(inputs + outputs) * factor / 1_000_000


class Rollout:
    """Keep only accounting state and a cursor into the append-only JSONL."""

    def __init__(self):
        self.path = None
        self.retry_after = 0
        self.identity = None
        self.offset = 0
        self.tier = None
        self.seen = set()
        self.tokens = 0
        self.usd = Decimal(0)
        self.complete = True

    def read(self, home, thread_id):
        if self.path is None and time.monotonic() >= self.retry_after:
            self.retry_after = time.monotonic() + 10
            pattern = f"*/*/*/rollout-*-{thread_id}.jsonl"
            self.path = next((home / "sessions").glob(pattern), None)
        if not self.path:
            return None
        stat = self.path.stat()
        identity = (stat.st_dev, stat.st_ino)
        if self.identity != identity or stat.st_size < self.offset:
            path = self.path
            self.__init__()
            self.path, self.identity = path, identity
        if stat.st_size > self.offset:
            with self.path.open("rb") as stream:
                stream.seek(self.offset)
                while line := stream.readline():
                    if not line.endswith(b"\n"):
                        break
                    if b'token_usage_record' in line or b'thread_settings_applied' in line:
                        self.consume(json.loads(line), thread_id)
                    self.offset = stream.tell()
        if self.seen and not self.complete:
            raise ValueError("Cannot price the entire thread")
        return self.usd if self.seen else None

    def consume(self, event, thread_id):
        data = event["payload"]
        if event["type"] == "event_msg" and data.get("type") == "thread_settings_applied":
            self.tier = data["thread_settings"].get("service_tier")
        if event["type"] != "token_usage_record" or data["thread_id"] != thread_id:
            return
        key = data["response_id"]
        if not key:
            raise ValueError("Missing response ID")
        if key in self.seen:
            return
        self.seen.add(key)
        try:
            usage = data["usage"]
            self.usd += estimate(data["model"], data.get("service_tier", self.tier), usage)
            self.tokens += usage["input_tokens"] + usage["output_tokens"]
            cumulative = (data.get("thread_token_usage") or {}).get("total_tokens")
            if cumulative is not None and self.tokens != cumulative:
                self.complete = False
        except (KeyError, TypeError, ValueError):
            self.complete = False


@lru_cache(maxsize=8)
def rollout(home, thread_id):
    return Rollout()


def cost_label(thread):
    usage = thread.get("usage", {})
    native = (usage.get("cost") or {}).get("total_cost_usd")
    if native is not None:
        return f"cost ${native:.2f}"
    thread_id = thread.get("id") or ""
    usd = None
    try:
        if re.fullmatch(r"[0-9a-fA-F-]{36}", thread_id):
            home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
            try:
                usd = rollout(home, thread_id).read(home, thread_id)
            except OSError:
                pass
        if usd is None:
            model = thread["model"]
            usd = estimate(model.get("id") or model["display_name"].lower(),
                           model.get("service_tier"), usage["total"], aggregate=True)
        return f"cost ≈${usd:.2f}"
    except (KeyError, TypeError, ValueError, OSError, ArithmeticError, AttributeError):
        return "cost --"
