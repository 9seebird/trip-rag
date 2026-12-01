"""No credentials/network: concurrency, ambiguous failures and quota transitions."""
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from ingest import openai_fallback as f


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "budget.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_two_apps_concurrent_reservations_cannot_overspend(self):
        def run(_):
            try:
                return f.Budget(self.path, 1000).reserve(100)
            except f.BackupUnavailable:
                return None
        with ThreadPoolExecutor(max_workers=12) as pool:
            successes = [x for x in pool.map(run, range(30)) if x]
        self.assertEqual(len(successes), 10)

    def test_settle_releases_only_verified_unused_tokens(self):
        b = f.Budget(self.path, 1000)
        ticket = b.reserve(900)
        b.settle(ticket, None)
        with self.assertRaises(f.BackupUnavailable):
            b.reserve(101)
        b.settle(ticket, {"prompt_tokens": 100, "completion_tokens": 50})
        b.reserve(850)
        with self.assertRaises(f.BackupUnavailable):
            b.reserve(1)

    def test_status_is_read_only_and_reports_shared_accounting(self):
        b = f.Budget(self.path, 1000)
        self.assertFalse(b.status()["available"])
        self.assertFalse(self.path.exists())
        ticket = b.reserve(500)
        b.settle(ticket, {"prompt_tokens": 20, "completion_tokens": 5})
        self.assertEqual(f.Budget(self.path, 1000).status()["used_or_reserved"], 25)

    def test_day_uses_utc_and_other_client_cannot_raise_cap(self):
        now = [datetime(2026, 12, 1, 23, 59, tzinfo=timezone.utc)]
        b = f.Budget(self.path, 1000, lambda: now[0])
        b.reserve(1000)
        with self.assertRaises(f.BackupUnavailable):
            f.Budget(self.path, 2000, lambda: now[0]).reserve(1)
        now[0] = datetime(2026, 12, 2, 0, 0, tzinfo=timezone.utc)
        b.reserve(1000)

    def test_provider_only_signatures_removed_without_mutation(self):
        original = [{"role": "assistant", "content": None, "tool_calls": [{
            "id": "call1", "type": "function", "function": {"name": "lookup", "arguments": "{}"},
            "extra_content": {"google": {"thought_signature": "signature"}}}]}]
        clean = f.canonical_messages(original)
        self.assertNotIn("extra_content", clean[0]["tool_calls"][0])
        self.assertIn("extra_content", original[0]["tool_calls"][0])

    def test_eligibility_and_tool_verification_block_network(self):
        calls = []
        env = {"OPENAI_FALLBACK_ENABLED": "1", "OPENAI_FALLBACK_API_KEY": "test-only",
               "OPENAI_FALLBACK_BUDGET_DB": str(self.path)}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(f.BackupUnavailable):
                f.complete([], send=lambda *x: calls.append(x))
            os.environ["OPENAI_FALLBACK_ELIGIBLE_CONFIRMED"] = "1"
            with self.assertRaises(f.BackupUnavailable):
                f.complete([], tools=[{"type": "function"}], send=lambda *x: calls.append(x))
        self.assertEqual(calls, [])

    def test_private_key_file_can_be_filled_later_without_changing_primary_key(self):
        keyfile = Path(self.tmp.name) / "openai-api-key"
        env = {"OPENAI_FALLBACK_KEY_FILE": str(keyfile), "OPENAI_API_KEY": "primary-google-test"}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(f.api_key(), "")
            keyfile.write_text("test-only-backup-key\n")
            self.assertEqual(f.api_key(), "test-only-backup-key")
            self.assertEqual(os.environ["OPENAI_API_KEY"], "primary-google-test")
            os.environ["OPENAI_FALLBACK_API_KEY"] = "explicit-test-override"
            self.assertEqual(f.api_key(), "explicit-test-override")

    def test_one_attempt_and_unreturned_usage_stays_reserved(self):
        calls = []
        def broken(*args):
            calls.append(args)
            raise TimeoutError()
        env = {"OPENAI_FALLBACK_ENABLED": "1", "OPENAI_FALLBACK_ELIGIBLE_CONFIRMED": "1",
               "OPENAI_FALLBACK_API_KEY": "test-only", "OPENAI_FALLBACK_BUDGET_DB": str(self.path),
               "OPENAI_FALLBACK_DAILY_TOKENS": "2000"}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(f.BackupUnavailable):
                f.complete([{"role": "user", "content": "hello"}], max_tokens=1, send=broken)
            with self.assertRaises(f.BackupUnavailable):
                f.complete([{"role": "user", "content": "hello"}], max_tokens=1, send=broken)
        self.assertEqual(len(calls), 1)

    def test_images_and_oversized_inputs_are_rejected_before_network(self):
        with self.assertRaises(f.BackupUnavailable):
            f.reservation_size({"messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "https://example.com/image.png"}}]}],
                "max_completion_tokens": 10})
        with self.assertRaises(f.BackupUnavailable):
            f.reservation_size({"messages": [{"role": "user", "content": "가" * 100000}],
                                "max_completion_tokens": 10})


if __name__ == "__main__":
    unittest.main()
