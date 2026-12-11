"""Offline synthetic Cursor session-store tests."""
import json
import ast
import stat
import sys
import tempfile
import types
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import cursor_usage as c


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "secrets" / "cursor-sessions.json"
        self.token = "fixture-token%3A123"

    def store(self, age=0, label="Vinícius"):
        self.path.parent.mkdir(mode=0o700, exist_ok=True)
        self.path.write_text(json.dumps({"version": 1, "profiles": {"Profile 2": {
            "label": label, "cookie": self.token,
            "captured_at": (datetime.now(timezone.utc) - timedelta(seconds=age)).isoformat()}}}))
        self.path.chmod(0o600)

    def test_parser_strict_host_method_and_value(self):
        cmd = f"curl '{c.URL}' -X GET -H 'cookie: other=1; {c.COOKIE}={self.token}; x=y' --compressed"
        self.assertEqual(c.parse_curl(cmd), self.token)
        for bad in (cmd.replace(c.URL, "https://evil.test/api/usage-summary"),
                    cmd + " --data 'x=1'", cmd + " 'https://evil.test'",
                    cmd.replace("-X GET", "-X POST"),
                    cmd.replace("other=1; ", f"{c.COOKIE}=duplicate; ")):
            with self.assertRaises(c.CursorUnavailable) as error:
                c.parse_curl(bad)
            self.assertNotIn(self.token, str(error.exception))

    def test_permissions_staleness_label_and_primary(self):
        self.store()
        with patch.object(c, "chrome_secret", side_effect=AssertionError("keychain")):
            self.assertEqual(c.resolve_cookie("Profile 2", "Vinícius", path=self.path), self.token)
        self.path.chmod(0o644)
        with self.assertRaises(c.CursorUnavailable):
            c.stored_cookie("Profile 2", "Vinícius", self.path)
        self.path.chmod(0o600)
        self.path.parent.chmod(0o755)
        with self.assertRaises(c.CursorUnavailable):
            c.stored_cookie("Profile 2", "Vinícius", self.path)
        self.path.parent.chmod(0o700)
        self.store(age=c.MAX_AGE_SECONDS + 10)
        with self.assertRaisesRegex(c.CursorUnavailable, "expirada"):
            c.stored_cookie("Profile 2", "Vinícius", self.path)
        self.store(label="wrong")
        with self.assertRaises(c.CursorUnavailable):
            c.stored_cookie("Profile 2", "Vinícius", self.path)

    def test_import_atomic_and_sanitized_failure(self):
        command = f"curl '{c.URL}' -H 'cookie: {c.COOKIE}={self.token}'".encode()
        with patch.object(c.subprocess, "run", return_value=type("P", (), {"stdout": command})()):
            c.import_from_clipboard("Profile 2", path=self.path)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)
        self.assertEqual(c.stored_cookie("Profile 2", "Vinícius", self.path), self.token)
        with patch.object(c.subprocess, "run", side_effect=RuntimeError(self.token)):
            with self.assertRaises(c.CursorUnavailable) as error:
                c.import_from_clipboard("Profile 3", path=self.path)
            self.assertNotIn(self.token, str(error.exception))

    def test_missing_profile_fallback_and_401_fail_closed(self):
        self.store()
        with patch.object(c, "_cookie", return_value="chrome-fixture") as read:
            self.assertEqual(c.resolve_cookie("Profile 3", "Support", path=self.path, secret=b"fixture"), "chrome-fixture")
            read.assert_called_once()
        def unauthorized(*args, **kwargs):
            raise urllib.error.HTTPError(c.URL, 401, self.token, {}, None)
        with patch.object(c.urllib.request, "build_opener") as opener, patch.object(c, "chrome_secret", side_effect=AssertionError("fallback")):
            opener.return_value.open.side_effect = unauthorized
            with self.assertRaisesRegex(c.CursorUnavailable, "recusada") as error:
                c.get_summary(c.resolve_cookie("Profile 2", "Vinícius", path=self.path))
            self.assertNotIn(self.token, str(error.exception))
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual((req.full_url, req.get_method()), (c.URL, "GET"))
            self.assertEqual(req.get_header("Cookie"), f"{c.COOKIE}={self.token}")
            handlers = c.urllib.request.build_opener.call_args.args
            self.assertTrue(any(isinstance(h, c._NoRedirect) for h in handlers))
            self.assertTrue(any(isinstance(h, c.urllib.request.ProxyHandler) and h.proxies == {} for h in handlers))

    def test_quota_rows_independent_profiles_and_no_retry_on_denial(self):
        # Isolate only cursor_rows: importing quota-report executes its Hermes bootstrap.
        source = Path(__file__).with_name("quota-report.py").read_text()
        node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "cursor_rows")
        module = ast.Module(body=[node], type_ignores=[])
        fake = types.ModuleType("cursor_usage")
        fake.PROFILES = c.PROFILES
        fake.METER_NAMES = c.METER_NAMES
        fake.CursorUnavailable = c.CursorUnavailable
        calls = []
        def stored(profile, who):
            calls.append(("stored", profile))
            return profile + "-fixture"
        def read(profile, who, *, cookie, now=None):
            calls.append(("read", profile))
            if profile == "Profile 2":
                raise c.CursorUnavailable("sessão Cursor recusada")
            return {name: (25, "2026-11-09T14:30:00Z") for name in c.METER_NAMES}
        fake.stored_cookie = stored
        fake.read_dashboard_profile = read
        scope = {"brt": lambda value: value, "falta": lambda value, now=None: "em 20d"}
        with patch.dict(sys.modules, {"cursor_usage": fake}):
            exec(compile(module, "quota-report.py", "exec"), scope)
            rows = scope["cursor_rows"]()
        self.assertEqual(len(rows), 9)
        self.assertEqual(rows[0][2:5], ("não li", "—", "—"))
        self.assertEqual([item[1] for item in calls if item[0] == "stored"],
                         [p for p, _ in c.PROFILES])
        self.assertEqual(rows[3][2], "25%")


if __name__ == "__main__":
    unittest.main()
