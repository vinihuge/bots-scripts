import asyncio
import importlib.util
import pathlib
import re
import sys
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("zeus_llm_limits", ROOT / "__init__.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def fixture_table(rows):
    columns = ("Assinatura", "Conta", "Usado", "Reseta", "Falta", "Nota")
    rows = [(*row[:4], "—", row[4]) if len(row) == 5 else row for row in rows]
    widths = [max(len(columns[i]), *(len(row[i]) for row in rows)) for i in range(6)]
    def render(row):
        return "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row))
    return "```\n" + "\n".join([render(columns), render(tuple("-" * n for n in widths)), *(render(r) for r in rows)]) + "\n```"


class Tests(unittest.TestCase):
    def test_reset_countdown_fixed_brt_clock_and_rollover(self):
        brt = mod.BRT
        cases = [
            (datetime(2026, 10, 20, 0, 15, tzinfo=timezone.utc), "ter 20/10/2026 14:15", "em 17h"),
            (datetime(2026, 10, 20, 0, 15, tzinfo=timezone.utc), "sáb 24/10/2026 17:40", "em 4d 20h 25min"),
            (datetime(2026, 10, 20, 13, 45, tzinfo=timezone.utc), "ter 20/10/2026 14:15", "em 3h 30min"),
            (datetime(2026, 12, 31, 23, 0, tzinfo=brt), "sex 01/01/2027 02:00", "em 3h"),
            (datetime(2026, 10, 20, 14, 15, tzinfo=brt), "ter 20/10/2026 14:15", "agora"),
            (datetime(2026, 10, 20, 14, 14, 30, tzinfo=brt), "ter 20/10/2026 14:15", "em <1min"),
            (datetime(2026, 10, 20, 14, 16, tzinfo=brt), "ter 20/10/2026 14:15", "—"),
            (datetime(2026, 10, 19, 18, 15, tzinfo=brt), "seg 20/10/2026 14:15", "—"),
            (datetime(2026, 10, 19, 18, 15, tzinfo=brt), "ter 20/13/2026 14:15", "—"),
            (datetime(2026, 10, 19, 18, 15, tzinfo=brt), "ter 20/10 14:15", "—"),
            (datetime(2026, 10, 19, 18, 15, tzinfo=brt), "ter 20/10/2025 14:15", "—"),
            (datetime(2026, 10, 19, 18, 15, tzinfo=brt), "—", "—"),
            (datetime(2026, 10, 19, 18, 15, tzinfo=brt), "sem data", "—"),
        ]
        for now, reset, expected in cases:
            with self.subTest(now=now, reset=reset):
                self.assertEqual(mod._remaining(reset, now), expected)

    def test_falta_only_for_available_source_and_valid_reset(self):
        now = datetime(2026, 10, 20, 0, 15, tzinfo=timezone.utc)
        rows = [("xAI", "pessoal", "42%", "ter 20/10/2026 14:15", "safe"),
                ("xAI", "Cinara", "não li", "ter 20/10/2026 14:15", "unsafe"),
                ("  Api", "pessoal", "10%", "—", "safe")]
        table = mod._format_report(fixture_table(rows), now=now).split("```\n")[1].splitlines()
        self.assertIn("Falta", table[0])
        self.assertIn("em 17h", table[2])
        self.assertNotIn("em 17h", table[3])
        self.assertNotIn("em 17h", table[4])
        self.assertIn("não li", table[3])
        self.assertIn("—", table[3])

    def test_format_sanitizes_dynamic_values(self):
        rows = [("xAI", "pessoal", "42%", "seg 19/10/2026 09:00", "safe"),
                ("Copilot", "vinihuge", "—", "—", "plan secret@example.com"),
                ("Unknown", "unknown", "10%", "—", "4111111111111111")]
        result = mod._format_report(fixture_table(rows))
        self.assertIn("42%", result)
        self.assertNotIn("Copilot", result)
        for secret in ("vinihuge", "secret@example.com", "4111111111111111", "Unknown"):
            self.assertNotIn(secret, result)

    def test_all_known_rows_and_safe_unavailable_reasons(self):
        rows = [
            ("xAI", "pessoal", "42%", "seg 19/10/2026 09:00", "API"),
            ("xAI", "Cinara", "não li", "—", "token secret@example.com"),
            ("  Api", "pessoal", "10%", "—", "parte da barra"),
            ("ChatGPT Pro", "Codex", "não li", "—", "source secret@example.com"),
            ("Cursor Models", "Vinícius", "não li", "—", "key 401"),
            ("Cursor Models", "Support", "não li", "—", "sem metro"),
            ("Cursor Models", "Cinara", "não li", "—", "sem metro"),
            ("Other Models", "Vinícius", "não li", "—", "sem metro"),
            ("Other Models", "Support", "não li", "—", "sem metro"),
            ("Other Models", "Cinara", "não li", "—", "sem metro"),
            ("Copilot", "vinihuge", "—", "—", "plan secret@example.com"),
            ("ChatGPT Pro", "chat", "não li", "—", "sem API"),
            ("Grok Bot", "Vinícius", "não li", "—", "sem API"),
            ("Grok Bot", "Support", "não li", "—", "sem API"),
            ("Grok Bot", "Cinara", "não li", "—", "sem API"),
            ("Claude Max", "chat/Code", "não li", "—", "sem API"),
            ("Claude Max", "crédito cloud", "não li", "—", "sem API"),
        ]
        raw = "prefix\n" + fixture_table(rows)
        result = mod._format_report(raw)
        for label in ("ChatGPT Pro", "Codex", "Grok Bot", "Claude Max", "crédito cloud", "API", "Support", "Cinara"):
            self.assertIn(label, result)
        self.assertNotIn("Copilot", result)
        self.assertNotIn("ChatGPT Pro · chat", result)
        self.assertIn("medidor semanal Grok Bot no Cursor indisponível", result)
        self.assertIn("sem API pessoal verificada", result)
        self.assertIn("sem API de saldo verificada", result)
        self.assertIn("não li", result)
        for secret in ("vinihuge", "secret@example.com", "key 401"):
            self.assertNotIn(secret, result)
        self.assertEqual(len(result.split("```\n")[1].splitlines()) - 3, len(rows) - 2)

    def test_exact_nine_cursor_meters_live_and_fallback_without_legacy_aggregate(self):
        now = datetime(2026, 10, 20, 10, 0, tzinfo=mod.BRT)
        accounts = ("Vinícius", "Support", "Cinara")
        names = ("Cursor Models", "Other Models", "Grok Bot")
        rows = [("Cursor", "Vinícius", "50%", "ter 20/10/2026 14:15", "em 4h 15min", "legacy"),
                ("Cursor", "Support", "50%", "—", "—", "legacy")]
        for account in accounts:
            for name in names:
                used = "42%" if account == "Vinícius" else "não li"
                reset = "ter 20/10/2026 14:15" if used == "42%" else "—"
                rows.append((name, account, used, reset, "em 4h 15min" if used == "42%" else "—", "untrusted secret@example.com"))
        rendered = mod._format_report(fixture_table(rows), now=now)
        table = rendered.split("```\n", 1)[1].splitlines()[2:-1]
        displayed = [tuple(re.split(r"\s{2,}", line.strip())[:2]) for line in table]
        self.assertEqual(displayed, [(name, account) for account in accounts for name in names])
        self.assertEqual(len(table), 9)
        self.assertNotIn("legacy", rendered)
        self.assertNotIn("secret@example.com", rendered)
        self.assertIn("Cursor dashboard API · uso mensal", rendered)
        self.assertIn("Cursor dashboard API · uso semanal (Grok Bot)", rendered)
        self.assertIn("medidor mensal Cursor indisponível", rendered)
        self.assertIn("medidor semanal Grok Bot no Cursor indisponível", rendered)
        for line in table[:3]:
            self.assertIn("em 4h 15min", line)
        for line in table[3:]:
            self.assertIn("não li", line)
            self.assertNotIn("fonte verificada", line)
            self.assertNotIn("em 4h 15min", line)

    def test_all_nine_cursor_meters_no_live_reading_are_not_marked_available(self):
        names = ("Cursor Models", "Other Models", "Grok Bot")
        accounts = ("Vinícius", "Support", "Cinara")
        rows = [(name, account, "não li", "—", "—", "untrusted unavailable")
                for account in accounts for name in names]
        result = mod._format_report(fixture_table(rows))
        table = result.split("```\n", 1)[1].splitlines()[2:-1]
        self.assertEqual(len(table), 9)
        for line in table:
            cells = re.split(r"\s{2,}", line.strip())
            self.assertEqual(cells[2:5], ["não li", "—", "—"])
            self.assertIn("indisponível", cells[5])
            self.assertNotIn("dashboard API · uso", line)
        self.assertNotIn("untrusted unavailable", result)

    def test_unavailable_zero_and_unknown_product_fail_closed(self):
        for used in ("0%", "—"):
            result = mod._format_report(fixture_table([("xAI", "pessoal", used, "—", "secret@example.com")]))
            self.assertIn("0%" if used == "0%" else "não li", result)
            if used == "—": self.assertIn("pessoal  não li", result)
            self.assertNotIn("secret@example.com", result)
        result = mod._format_report(fixture_table([("Unknown", "unknown", "99%", "—", "secret@example.com"), ("xAI", "pessoal", "—", "—", "safe")]))
        self.assertNotIn("Unknown", result)
        self.assertNotIn("99%", result)

    def test_bad_report_fails_closed(self):
        with self.assertRaises(ValueError):
            mod._format_report("not a table")

    def test_ack_authorize_async_and_visibility(self):
        class Client:
            def __init__(self, calls): self.calls = calls
            async def chat_postMessage(self, **kw):
                self.calls.append(("chat_postMessage", kw))
                return {"ok": True, "channel": kw["channel"], "ts": "123.456"}
        async def scenario(user, runner, channel="C123ABC", command="/llm-limits"):
            calls = []
            async def ack(**kw): calls.append(("ack", kw))
            async def respond(**kw): calls.append(("respond", kw))
            await mod.process(ack, {"command": command, "user_id": user, "channel_id": channel},
                              respond, Client(calls), runner)
            return calls
        def report(): return "mocked reading"
        calls = asyncio.run(scenario(mod.OWNER, report))
        self.assertEqual([c[0] for c in calls], ["ack", "chat_postMessage"])
        self.assertEqual(calls[0][1]["response_type"], "ephemeral")
        self.assertEqual(calls[1][1], {"channel": "C123ABC", "text": "mocked reading",
                                       "unfurl_links": False, "unfurl_media": False})
        def forbidden(): self.fail("unauthorized quota read")
        for user, channel, command in (("UOTHER", "C123ABC", "/llm-limits"),
                                       (mod.OWNER, "invalid", "/llm-limits"),
                                       (mod.OWNER, "C123ABC", "/wrong")):
            calls = asyncio.run(scenario(user, forbidden, channel, command))
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1]["response_type"], "ephemeral")
            self.assertNotIn("chat_postMessage", str(calls))
        def broken(): raise RuntimeError("secret@example.com")
        calls = asyncio.run(scenario(mod.OWNER, broken))
        self.assertEqual(calls[1][1]["response_type"], "ephemeral")
        self.assertNotIn("secret@example.com", str(calls))

    def test_failure_logs_safe_stage_and_type_only(self):
        class Client:
            async def chat_postMessage(self, **kw):
                raise RuntimeError("xoxb-secret@example.com")
        async def ack(**kw): pass
        async def respond(**kw): pass
        with patch.object(mod, "logger", create=True) as logger:
            asyncio.run(mod.process(ack, {"command": mod.COMMAND, "user_id": mod.OWNER,
                                          "channel_id": "C123ABC"}, respond, Client(), lambda: "safe table"))
        logger.warning.assert_called_once_with("llm-limits failure stage=%s type=%s", "post", "RuntimeError")
        self.assertNotIn("secret@example.com", str(logger.mock_calls))

    def test_public_post_failure_is_private_error_not_false_success(self):
        calls = []
        class Client:
            async def chat_postMessage(self, **kw):
                calls.append(("chat_postMessage", kw))
                return {"ok": False, "error": "private provider data"}
        async def ack(**kw): calls.append(("ack", kw))
        async def respond(**kw): calls.append(("respond", kw))
        asyncio.run(mod.process(ack, {"command": mod.COMMAND, "user_id": mod.OWNER,
                                      "channel_id": "G123ABC"}, respond, Client(), lambda: "safe table"))
        self.assertEqual([name for name, _ in calls], ["ack", "chat_postMessage", "respond"])
        self.assertEqual(calls[-1][1], {"response_type": "ephemeral", "text": mod.ERROR})

    def test_handle_uses_bolt_injected_client(self):
        calls = []
        class Client:
            async def chat_postMessage(self, **kw):
                calls.append(("post", kw))
                return {"ok": True, "channel": kw["channel"], "ts": "123.456"}
        async def ack(**kw): calls.append(("ack", kw))
        async def respond(**kw): calls.append(("respond", kw))
        with patch.object(mod, "_run_report", return_value="sanitized report"):
            asyncio.run(mod.handle(ack, {"command": mod.COMMAND, "user_id": mod.OWNER,
                                         "channel_id": "C123ABC"}, respond, Client()))
        self.assertEqual([name for name, _ in calls], ["ack", "post"])
        self.assertEqual(calls[1][1]["text"], "sanitized report")

    def test_factory_only_zeus_app_and_registration(self):
        class App:
            def __init__(self): self.commands = []
            def command(self, name):
                self.commands.append(name)
                return lambda handler: handler
        class Context:
            def register_platform_handler(self, platform, factory):
                self.platform, self.factory = platform, factory
        ctx = Context()
        mod.register(ctx)
        self.assertEqual(ctx.platform, "slack")
        app = App()
        with patch.object(mod, "_is_zeus", return_value=False):
            ctx.factory(app, object())
        self.assertEqual(app.commands, [])
        with patch.object(mod, "_is_zeus", return_value=True):
            ctx.factory(app, object())
        self.assertEqual(app.commands, ["/llm-limits"])

    def test_run_report_uses_python_for_non_executable_script(self):
        with patch.object(mod, "_sync_report", return_value="safe report") as sync:
            self.assertEqual(asyncio.run(mod._run_report()), "safe report")
        sync.assert_called_once()

    def test_script_failure_never_formats_stderr(self):
        def boom():
            err = RuntimeError("quota script failed")
            err.rc = 1
            raise err
        with patch.object(mod, "_sync_report", side_effect=boom):
            with self.assertRaisesRegex(RuntimeError, "quota script failed") as err:
                asyncio.run(mod._run_report())
        self.assertNotIn("xoxb-secret", str(err.exception))


if __name__ == "__main__": unittest.main()
