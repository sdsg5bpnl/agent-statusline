"""Unit tests for Antigravity CLI statusline."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import statusline as sl  # noqa: E402

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
TZ_TW = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 20, 6, 0, 0, tzinfo=timezone.utc)


def strip_ansi(s: str) -> str:
    return ANSI_RE.sub("", s)


def sample_payload(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "cwd": "/Users/u/codes/my-project",
        "workspace": {
            "current_dir": "/Users/u/codes/my-project",
            "project_dir": "/Users/u/codes/my-project",
        },
        "model": {
            "id": "Gemini 4 Neon (Medium)",
            "display_name": "Gemini 4 Neon (Medium)",
            "effort": "medium",
        },
        "context_window": {
            "context_window_size": 1_048_576,
            "used_percentage": 12.0,
        },
        "cost": {"total_usd": 1.234},
        "agent_state": "idle",
        "quota": {
            "gemini-5h": {
                "remaining_fraction": 0.58,
                "reset_time": "2026-12-20T18:00:00+08:00",
                "reset_in_seconds": 14400,
            },
            "gemini-weekly": {
                "remaining_fraction": 0.35,
                "reset_time": "2026-12-25T09:00:00+08:00",
                "reset_in_seconds": 400000,
            },
            "3p-5h": {
                "remaining_fraction": 0.15,
                "reset_time": "2026-12-20T19:30:00+08:00",
                "reset_in_seconds": 18000,
            },
            "3p-weekly": {
                "remaining_fraction": 0.90,
                "reset_time": "2026-12-26T10:00:00+08:00",
                "reset_in_seconds": 500000,
            },
        },
        "terminal_width": 160,
    }
    base.update(overrides)
    return base


class StatuslineTests(unittest.TestCase):
    def test_default_single_line_layout_and_alignment(self) -> None:
        repo = sl.RepoInfo(project="~/codes/my-project", branch="main", is_dirty=True)
        out = sl.render_statusline(sample_payload(), repo=repo, now=NOW, local_tz=TZ_TW)
        plain = strip_ansi(out)
        self.assertEqual(len(plain.splitlines()), 1)
        self.assertIn("~/codes/my-project (main*) │ Gemini 4 Neon (medium) │ 126k / 1M 12% │ cost $1.23 │ ○ idle", plain)
        self.assertTrue(plain.endswith("5h 42% ⟳ 18:00 │ 7d 65% ⟳ 12/25 09:00"))
        self.assertEqual(sl.cell_width(plain), 159)

    def test_identity_uses_default_foreground(self) -> None:
        repo = sl.RepoInfo(project="~/p", branch="main", is_dirty=True)
        out = sl.render_statusline(sample_payload(), repo=repo, now=NOW, local_tz=TZ_TW)
        self.assertTrue(out.startswith("~/p (main\x1b[33m*\x1b[0m)"))
        self.assertIn(" │ \x1b[0mGemini 4 Neon\x1b[2m (medium)\x1b[0m", out)

    def test_quota_colors_and_3p_bucket_selection(self) -> None:
        payload = sample_payload(
            model={"id": "claude-opus-4-6", "display_name": "Claude Opus 4.6 (High)", "effort": "high"},
        )
        out = sl.render_statusline(payload, repo=None, now=NOW, local_tz=TZ_TW)
        plain = strip_ansi(out)
        self.assertIn("Claude Opus 4.6 (high)", plain)
        self.assertIn("5h 85% ⟳ 19:30 │ 7d 10% ⟳ 12/26 10:00", plain)
        # 85% -> red (31), 10% -> green (32)
        self.assertIn("\x1b[31m85%\x1b[0m", out)
        self.assertIn("\x1b[32m10%\x1b[0m", out)

    def test_expired_quota_renders_dashes(self) -> None:
        past = (NOW - timedelta(minutes=5)).isoformat()
        payload = sample_payload(
            quota={
                "gemini-5h": {"remaining_fraction": 0.2, "reset_time": past},
                "gemini-weekly": {"remaining_fraction": 0.2, "reset_time": past},
            }
        )
        plain = strip_ansi(sl.render_statusline(payload, repo=None, now=NOW, local_tz=TZ_TW))
        self.assertIn("5h -- │ 7d --", plain)

    def test_context_thresholds_and_fallback(self) -> None:
        p75 = sample_payload(context_window={"context_window_size": 200_000, "used_percentage": 75.0})
        out75 = sl.render_statusline(p75, repo=None, now=NOW, local_tz=TZ_TW)
        self.assertIn("\x1b[33m 75%\x1b[0m", out75)

        p90 = sample_payload(context_window={"context_window_size": 200_000, "used_percentage": 90.0})
        out90 = sl.render_statusline(p90, repo=None, now=NOW, local_tz=TZ_TW)
        self.assertIn("\x1b[31m 90%\x1b[0m", out90)

        p_empty = sample_payload(context_window={"context_window_size": 1_048_576})
        plain_empty = strip_ansi(sl.render_statusline(p_empty, repo=None, now=NOW, local_tz=TZ_TW))
        self.assertIn("-- / 1M", plain_empty)

    def test_agent_states(self) -> None:
        working = sl.render_statusline(sample_payload(agent_state="working"), repo=None, now=NOW, local_tz=TZ_TW)
        self.assertIn("\x1b[1;33m● thinking\x1b[0m", working)

        confirm = sl.render_statusline(
            sample_payload(agent_state="tool_use", tool_confirmation_pending=True),
            repo=None,
            now=NOW,
            local_tz=TZ_TW,
        )
        self.assertIn("\x1b[1;33m● confirm\x1b[0m", confirm)

        err = sl.render_statusline(sample_payload(agent_state="error"), repo=None, now=NOW, local_tz=TZ_TW)
        self.assertIn("\x1b[1;31m● error\x1b[0m", err)

    def test_narrow_terminal_wraps_at_block_boundaries(self) -> None:
        out = sl.render_statusline(sample_payload(terminal_width=45), repo=None, now=NOW, local_tz=TZ_TW)
        lines = strip_ansi(out).splitlines()
        self.assertGreaterEqual(len(lines), 2)
        for line in lines:
            self.assertLessEqual(sl.cell_width(line), 44)

    def test_single_oversized_block_truncates_with_ellipsis(self) -> None:
        repo = sl.RepoInfo(project="~/very/long/workspace/path/to/project", branch="feature/long-branch", is_dirty=False)
        out = sl.render_statusline(
            sample_payload(terminal_width=21),
            layout_text=json.dumps({"lines": ["{repo}"]}),
            repo=repo,
            now=NOW,
            local_tz=TZ_TW,
        )
        plain = strip_ansi(out)
        self.assertTrue(plain.endswith("…"))
        self.assertEqual(sl.cell_width(plain), 20)

    def test_custom_layout_text_attachment_and_blank_lines(self) -> None:
        cfg = json.dumps({"lines": ["", ">w< || 用量 {5h} 喔", ""]})
        out = sl.render_statusline(sample_payload(terminal_width=80), layout_text=cfg, repo=None, now=NOW, local_tz=TZ_TW)
        lines = strip_ansi(out).splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0], " ")
        self.assertTrue(lines[1].startswith(">w<"))
        self.assertTrue(lines[1].endswith("用量 5h 42% ⟳ 18:00 喔"))
        self.assertEqual(lines[2], " ")

    def test_unknown_block_and_invalid_json_show_red_error(self) -> None:
        bad_block = sl.render_statusline(
            sample_payload(terminal_width=80),
            layout_text=json.dumps({"lines": ["{model} {modle}"]}),
            repo=None,
            now=NOW,
            local_tz=TZ_TW,
        )
        self.assertIn("\x1b[31m{modle}?\x1b[0m", bad_block)

        bad_json = sl.render_statusline(
            sample_payload(terminal_width=140),
            layout_text="{ lines: ",
            repo=None,
            now=NOW,
            local_tz=TZ_TW,
        )
        lines = strip_ansi(bad_json).splitlines()
        self.assertEqual(lines[0], "statusline.json：不是合法的 JSON")
        self.assertEqual(len(lines), 2)

    def test_max_five_rows(self) -> None:
        cfg = json.dumps({"lines": ["{model}"] * 7})
        out = sl.render_statusline(sample_payload(terminal_width=80), layout_text=cfg, repo=None, now=NOW, local_tz=TZ_TW)
        self.assertEqual(len(out.splitlines()), 5)

    def test_cli_stdin_invocation(self) -> None:
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "statusline.py")
        payload = sample_payload(
            cwd=os.getcwd(),
            workspace={"current_dir": os.getcwd(), "project_dir": os.getcwd()},
        )
        res = subprocess.run(
            [sys.executable, script],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            check=True,
        )
        plain = strip_ansi(res.stdout)
        self.assertIn("Gemini 4 Neon (medium)", plain)
        self.assertIn("○ idle", plain)

    def test_cost_fallback_from_transcript_with_mixed_models(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            transcript = os.path.join(tmp, "transcript.jsonl")
            entries = [
                {"step_index": 0, "type": "USER_INPUT", "content": "hi"},
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "model": "gemini-4-neon-medium",
                    "input_tokens": 100_000,
                    "cache_read_tokens": 200_000,
                    "output_tokens": 10_000,
                },
                {
                    "step_index": 2,
                    "type": "PLANNER_RESPONSE",
                    "model": "gemini-4-hydrogen-low",
                    "input_tokens": 100_000,
                    "cache_read_tokens": 0,
                    "output_tokens": 20_000,
                },
            ]
            with open(transcript, "w", encoding="utf-8") as f:
                for e in entries:
                    f.write(json.dumps(e) + "\n")

            payload = sample_payload(transcript_path=transcript)
            del payload["cost"]
            plain = strip_ansi(sl.render_statusline(payload, repo=None, now=NOW, local_tz=TZ_TW))
            # Neon: 0.30 + 0.03 + 0.15 = 0.48; Hydrogen: 0.15 + 0.15 = 0.30; total = 0.78
            self.assertIn("cost ≈$0.78", plain)

    def test_cost_transcript_path_antigravity_cli_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            real_path = os.path.join(
                tmp,
                ".gemini",
                "antigravity-cli",
                "brain",
                "conv-123",
                ".system_generated",
                "logs",
                "transcript.jsonl",
            )
            os.makedirs(os.path.dirname(real_path), exist_ok=True)
            with open(real_path, "w", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "type": "PLANNER_RESPONSE",
                            "model": "gemini-4-carbon-high",
                            "input_tokens": 50_000,
                            "cache_read_tokens": 0,
                            "output_tokens": 10_000,
                        }
                    )
                    + "\n"
                )

            payload_path = real_path.replace("/.gemini/antigravity-cli/", "/.gemini/antigravity/")
            payload = sample_payload(transcript_path=payload_path)
            del payload["cost"]
            plain = strip_ansi(sl.render_statusline(payload, repo=None, now=NOW, local_tz=TZ_TW))
            # Carbon: 0.20 + 0.20 = 0.40
            self.assertIn("cost ≈$0.40", plain)

    def test_cost_fallback_from_context_window_when_no_transcript(self) -> None:
        payload = sample_payload(
            model={"id": "Gemini Neon (Medium)", "display_name": "Gemini Neon (Medium)", "effort": "medium"},
            context_window={
                "context_window_size": 1_048_576,
                "used_percentage": 10.0,
                "total_input_tokens": 100_000,
                "total_output_tokens": 10_000,
            },
        )
        del payload["cost"]
        plain = strip_ansi(sl.render_statusline(payload, repo=None, now=NOW, local_tz=TZ_TW))
        # Neon: 0.30 + 0.15 = 0.45
        self.assertIn("cost ≈$0.45", plain)

    def test_cost_unknown_model_or_zero_usage_renders_dashes(self) -> None:
        payload_unknown = sample_payload(
            model={"id": "unknown-model", "display_name": "Unknown Model"},
            context_window={"total_input_tokens": 50_000, "total_output_tokens": 5_000},
        )
        del payload_unknown["cost"]
        plain_unknown = strip_ansi(sl.render_statusline(payload_unknown, repo=None, now=NOW, local_tz=TZ_TW))
        self.assertIn("cost --", plain_unknown)

        payload_empty = sample_payload()
        del payload_empty["cost"]
        plain_empty = strip_ansi(sl.render_statusline(payload_empty, repo=None, now=NOW, local_tz=TZ_TW))
        self.assertIn("cost --", plain_empty)

    def test_pricing_json_loads_and_handles_missing_or_invalid_file(self) -> None:
        rules = sl.load_pricing_rules(sl.PRICING_PATH)
        self.assertGreaterEqual(len(rules), 6)
        self.assertIsNotNone(sl.lookup_pricing("gemini-4-carbon-high", rules=rules))
        self.assertIsNotNone(sl.lookup_pricing("Gemini Neon (Medium)", rules=rules))
        self.assertIsNotNone(sl.lookup_pricing("gemini-4-hydrogen-low", rules=rules))
        self.assertIsNotNone(sl.lookup_pricing("Claude Opus 4.6 (High)", rules=rules))
        self.assertIsNotNone(sl.lookup_pricing("claude-sonnet-4-6", rules=rules))
        self.assertIsNotNone(sl.lookup_pricing("claude-haiku-4-5", rules=rules))

        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "missing.json")
            self.assertEqual(sl.load_pricing_rules(missing), ())

            broken = os.path.join(tmp, "broken.json")
            with open(broken, "w", encoding="utf-8") as f:
                f.write("{ not valid json")
            self.assertEqual(sl.load_pricing_rules(broken), ())


if __name__ == "__main__":
    unittest.main()
