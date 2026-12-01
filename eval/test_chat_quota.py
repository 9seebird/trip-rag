import unittest
from unittest.mock import patch

from ingest import bizrouter as b


class ChatQuotaTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.multiple(b, LLM_PROVIDER="gemini", FALLBACK_CHAT_BASE="",
                                  _gemini_cooldown=b.openai_fallback.Cooldown())
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_quota_switches_once_and_logs_actual_backup_model(self):
        data = {"choices": [{"message": {"content": "backup"}}], "usage": {"total_tokens": 15}}
        with patch.object(b.openai_fallback, "enabled", return_value=True), \
             patch.object(b, "_openai", side_effect=b.ModelHTTPError(429, "quota")) as primary, \
             patch.object(b.openai_fallback, "complete", return_value=data) as backup, \
             patch.object(b, "log_call") as log:
            self.assertEqual(b.chat(None, []), "backup")
            self.assertEqual(b.chat(None, []), "backup")
            self.assertEqual(primary.call_count, 1)
            self.assertEqual(backup.call_count, 2)
            self.assertEqual(primary.call_args.kwargs["wait_429"], False)
            self.assertEqual(log.call_args.args[1], "openai-fallback")

    def test_auth_and_server_error_do_not_trigger_free_backup(self):
        for status in (400, 401, 403, 500):
            with patch.object(b.openai_fallback, "enabled", return_value=True), \
                 patch.object(b, "_openai", side_effect=b.ModelHTTPError(status, "error")), \
                 patch.object(b.openai_fallback, "complete") as backup:
                with self.assertRaises(b.ModelHTTPError):
                    b.chat(None, [])
                backup.assert_not_called()

    def test_normal_gemini_response_never_calls_backup(self):
        with patch.object(b.openai_fallback, "enabled", return_value=True), \
             patch.object(b, "_openai", return_value={"choices": [{"message": {"content": "gemini"}}]}), \
             patch.object(b.openai_fallback, "complete") as backup:
            self.assertEqual(b.chat(None, []), "gemini")
            backup.assert_not_called()


if __name__ == "__main__":
    unittest.main()
