"""Offline fixtures for the three distinct Cursor dashboard meters."""
import ast
import json
import sys
import types
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import cursor_usage as c


MONTHLY = {"planUsage": {"autoPercentUsed": 38.29, "apiPercentUsed": 100},
           "billingCycleEnd": "1794234600000"}
WEEKLY = {"usagePercent": 54.626828, "nextResetTimestampUtc": "2026-10-23T14:30:00Z"}


class MeterTests(unittest.TestCase):
    def test_parse_independent_meters_and_resets(self):
        now = datetime(2026, 10, 20, tzinfo=timezone.utc)
        meters = c.parse_dashboard_meters(MONTHLY, WEEKLY, now=now)
        self.assertEqual(set(meters), {"Cursor Models", "Other Models", "Grok Bot"})
        self.assertEqual([meters[k][0] for k in meters], [38.29, 100, 54.626828])
        self.assertEqual(meters["Cursor Models"][1], meters["Other Models"][1])
        self.assertEqual(meters["Grok Bot"][1], "2026-10-23T14:30:00+00:00")

    def test_missing_invalid_or_stale_meters_fail_individually(self):
        now = datetime(2026, 10, 20, tzinfo=timezone.utc)
        for invalid in (None, -1, 101, True, "43", float("nan")):
            with self.subTest(invalid=invalid):
                monthly = {"planUsage": {"autoPercentUsed": invalid, "apiPercentUsed": 20},
                           "billingCycleEnd": "1794234600000"}
                meters = c.parse_dashboard_meters(monthly, WEEKLY, now=now)
                self.assertIsNone(meters["Cursor Models"][0])
                self.assertEqual(meters["Other Models"][0], 20)
                self.assertEqual(meters["Grok Bot"][0], WEEKLY["usagePercent"])
        stale = dict(MONTHLY, billingCycleEnd=1600000000000)
        self.assertIsNone(c.parse_dashboard_meters(stale, WEEKLY, now=now)["Cursor Models"][0])
        bad_week = dict(WEEKLY, nextResetTimestampUtc="2020-01-01T00:00:00Z")
        self.assertIsNone(c.parse_dashboard_meters(MONTHLY, bad_week, now=now)["Grok Bot"][0])

    def test_post_contract_and_no_redirect_proxy_or_secret_in_error(self):
        requests = []
        class Response:
            status = 200
            headers = {}
            def __init__(self, data): self.data = data
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, n): return json.dumps(self.data).encode()
        class Opener:
            def open(self, req, timeout):
                requests.append(req)
                return Response(MONTHLY if req.full_url.endswith("GetCurrentPeriodUsage") else WEEKLY)
        with patch.object(c.urllib.request, "build_opener", return_value=Opener()) as build:
            a, b = c.get_dashboard_usage("synthetic-secret")
        self.assertEqual((a, b), (MONTHLY, WEEKLY))
        self.assertEqual(len(requests), 2)
        for req in requests:
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.data, b"{}")
            self.assertEqual(req.get_header("Authorization"), "Bearer synthetic-secret")
            self.assertEqual(req.get_header("Content-type"), "application/json")
            self.assertEqual(req.get_header("Connect-protocol-version"), "1")
            self.assertTrue(req.full_url.startswith("https://api2.cursor.sh/aiserver.v1.DashboardService/"))
        self.assertTrue(any(isinstance(h, c._NoRedirect) for h in build.call_args.args))
        self.assertTrue(any(isinstance(h, c.urllib.request.ProxyHandler) and h.proxies == {} for h in build.call_args.args))
        def reject(*args, **kwargs):
            raise urllib.error.HTTPError(c.DASHBOARD_URL, 401, "synthetic-secret", {}, None)
        with patch.object(c.urllib.request, "build_opener") as build:
            build.return_value.open.side_effect = reject
            with self.assertRaises(c.CursorUnavailable) as err:
                c.get_dashboard_usage("synthetic-secret")
            self.assertNotIn("synthetic-secret", str(err.exception))

    def test_cookie_to_bearer_and_partial_rpc_failure(self):
        self.assertEqual(c._bearer_from_cookie("user%3A%3Aabc.def.ghi"), "abc.def.ghi")
        for bad in ("abc.def.ghi", "user%3A%3Aabc", "user%3A%3Aabc.def.ghi%3Aextra"):
            with self.assertRaises(c.CursorUnavailable): c._bearer_from_cookie(bad)
        def fetch(bearer, method):
            self.assertEqual(bearer, "abc.def.ghi")
            if method == "GetCurrentPeriodUsage": raise c.CursorUnavailable("private failure")
            return WEEKLY
        meters = c.read_dashboard_profile("Profile 2", "Vinícius", cookie="user%3A%3Aabc.def.ghi",
                                          fetch=fetch, now=datetime(2026, 10, 20, tzinfo=timezone.utc))
        self.assertIsNone(meters["Cursor Models"][0])
        self.assertIsNone(meters["Other Models"][0])
        self.assertEqual(meters["Grok Bot"][0], 54.626828)

    def test_report_three_rows_per_profile_and_sao_paulo_remaining(self):
        source = Path(__file__).with_name("quota-report.py").read_text()
        nodes = ast.parse(source).body
        selected = [ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)] + [n for n in nodes if isinstance(n, ast.FunctionDef) and n.name in ("brt", "falta", "cursor_rows")]
        fake = types.ModuleType("cursor_usage")
        fake.PROFILES = c.PROFILES
        fake.METER_NAMES = c.METER_NAMES
        fake.CursorUnavailable = c.CursorUnavailable
        fake.stored_cookie = lambda profile, who: profile + "-fixture"
        fake.read_dashboard_profile = lambda profile, who, *, cookie, now=None: {
            "Cursor Models": (38.29, "2026-11-09T14:30:00Z"),
            "Other Models": (100, "2026-11-09T14:30:00Z"),
            "Grok Bot": (54.626828, "2026-10-23T14:30:00Z"),
        }
        scope = {"datetime": datetime, "timezone": timezone, "TZ": ZoneInfo("America/Sao_Paulo"),
                 "WEEK": ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")}
        with patch.dict(sys.modules, {"cursor_usage": fake}):
            exec(compile(ast.fix_missing_locations(ast.Module(body=selected, type_ignores=[])), "quota-report.py", "exec"), scope)
            rows = scope["cursor_rows"](now=datetime(2026, 10, 20, tzinfo=timezone.utc))
        self.assertEqual(len(rows), 9)
        self.assertEqual([r[0] for r in rows[:3]], ["Cursor Models", "Other Models", "Grok Bot"])
        self.assertEqual([r[2] for r in rows[:3]], ["38%", "100%", "55%"])
        self.assertIn("09/11/2026 11:30", rows[0][3])
        self.assertIn("23/10/2026 11:30", rows[2][3])
        self.assertEqual(rows[2][4], "em 3d 14h 30min")

    def test_profile_failure_does_not_mask_other_profiles(self):
        source = Path(__file__).with_name("quota-report.py").read_text()
        node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "cursor_rows")
        fake = types.ModuleType("cursor_usage")
        fake.PROFILES = c.PROFILES
        fake.METER_NAMES = c.METER_NAMES
        fake.CursorUnavailable = c.CursorUnavailable
        fake.stored_cookie = lambda p, w: p + "-fixture"
        def read(p, w, *, cookie, now=None):
            if p == "Profile 2": raise c.CursorUnavailable("sessão Cursor recusada")
            return {"Cursor Models": (1.743333, "2026-11-11T23:58:00Z"), "Other Models": (89.718182, "2026-11-11T23:58:00Z"), "Grok Bot": (5.113598, "2026-10-25T19:56:00Z")}
        fake.read_dashboard_profile = read
        scope = {"brt": lambda value: value, "falta": lambda value, now=None: "—"}
        with patch.dict(sys.modules, {"cursor_usage": fake}):
            exec(compile(ast.Module(body=[node], type_ignores=[]), "quota-report.py", "exec"), scope)
            rows = scope["cursor_rows"](now=datetime(2026, 10, 20, tzinfo=timezone.utc))
        self.assertEqual(len(rows), 9)
        self.assertEqual([r[2] for r in rows[:3]], ["não li"] * 3)
        self.assertEqual([r[2] for r in rows[3:6]], ["2%", "90%", "5%"])
        self.assertNotIn("fixture", str(rows))


if __name__ == "__main__": unittest.main()
