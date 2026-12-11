"""Synthetic offline tests for public CNJ lookup safety boundaries."""
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import datajud
import djen


def number():
    base = "000000120268260001"
    return base[:7] + f"{98 - int(base + '00') % 97:02d}" + base[7:]


class Response:
    def __init__(self, payload, url=None):
        self.payload = payload
        self.url = url
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self, size=-1):
        return self.payload[:size]
    def geturl(self):
        return self.url or djen.BASE


class DataJudTests(unittest.TestCase):
    def test_complete_result_and_empty_legacy_shape(self):
        n = number()
        for payload in ({"hits": {"total": {"value": 1, "relation": "eq"}, "hits": [{"_source": {"numeroProcesso": n}}]}}, {"hits": {"hits": []}}):
            self.assertEqual(datajud.validate_response(payload, n), payload)

    def test_partial_malformed_and_mismatched_fail_closed(self):
        n = number()
        cases = [None, [], {}, {"timed_out": True, "hits": {"hits": []}},
                 {"_shards": {"failed": 1}, "hits": {"hits": []}},
                 {"hits": {"hits": "invalid"}}, {"hits": {"total": 2, "hits": []}},
                 {"hits": {"total": {"value": 1, "relation": "gte"}, "hits": []}},
                 {"hits": {"hits": [None]}},
                 {"hits": {"hits": [{"_source": {"numeroProcesso": "other"}}]}}]
        for payload in cases:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                datajud.validate_response(payload, n)

    def test_bounded_body(self):
        with self.assertRaises(ValueError):
            datajud.read_json_bounded(Response(b" " * (datajud.MAX_RESPONSE + 1)))

    def test_invalid_response_does_not_overwrite_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.json"
            out.write_text("prior")
            with patch.object(datajud, "public_key", return_value="synthetic"), patch("urllib.request.urlopen", return_value=Response(b'{"timed_out":true,"hits":{"hits":[]}}')):
                self.assertEqual(datajud.main(["--alias", "tjsp", "--numero", number(), "--output", str(out)]), 1)
            self.assertEqual(out.read_text(), "prior")


class DJENTests(unittest.TestCase):
    def test_dry_run_offline_exact_documented_params_private(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(djen, "open_official", side_effect=AssertionError("network")):
            out = Path(tmp) / "result.json"
            args = ["--numero", number(), "--inicio", "2026-01-01", "--fim", "2026-01-02", "--output", str(out), "--dry-run"]
            self.assertEqual(djen.main(args), 0)
            result = json.loads(out.read_text())
            self.assertEqual(result["method"], "GET")
            self.assertEqual(result["url"], djen.BASE + "?numeroProcesso=" + number() + "&dataDisponibilizacaoInicio=2026-01-01&dataDisponibilizacaoFim=2026-01-02")
            self.assertEqual(os.stat(out).st_mode & 0o777, 0o600)

    def test_live_get_only_official_url_no_auth_and_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.json"
            payload = {"count": 1, "items": [{"numero_processo": number(), "texto": "synthetic"}]}
            def open_request(req, timeout):
                self.assertEqual(req.get_method(), "GET")
                self.assertEqual(req.full_url, djen.BASE + "?numeroProcesso=" + number())
                self.assertIsNone(req.data)
                self.assertIsNone(req.get_header("Authorization"))
                self.assertEqual(timeout, 15)
                return Response(json.dumps(payload).encode())
            with patch.object(djen, "open_official", side_effect=open_request) as mock:
                self.assertEqual(djen.main(["--numero", number(), "--output", str(out)]), 0)
                self.assertEqual(mock.call_count, 1)
            saved = json.loads(out.read_text())
            self.assertEqual(saved["response"], payload)
            self.assertIn("não equivale a ciência", saved["warning"])

    def test_bad_input_no_network_or_output(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(djen, "open_official", side_effect=AssertionError("network")):
            out = Path(tmp) / "result.json"
            for extra in (["--numero", "123"], ["--numero", number(), "--inicio", "2026-02-03", "--fim", "2026-01-01"]):
                self.assertEqual(djen.main(extra + ["--output", str(out)]), 1)
                self.assertFalse(out.exists())

    def test_response_validation_fail_closed(self):
        n = number()
        cases = [None, [], {}, {"count": 0, "items": {}}, {"count": True, "items": []},
                 {"count": 2, "items": []}, {"count": 101, "items": [{"numero_processo": n}] * 101},
                 {"count": 1, "items": [None]}, {"count": 1, "items": [{"numero_processo": "other"}]}]
        for payload in cases:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                djen.validate_response(payload, n)

    def test_bounded_response_and_redirect(self):
        self.assertIsNone(djen.NoRedirect().redirect_request(None, None, 302, "redirect", {}, "https://example.invalid/"))
        with patch.object(djen, "open_official", return_value=Response(b" " * (djen.MAX_RESPONSE + 1))):
            with self.assertRaises(ValueError):
                djen.fetch(djen.BASE + "?numeroProcesso=" + number())
        with patch.object(djen, "open_official", return_value=Response(b'{}', "https://example.invalid/")):
            with self.assertRaises(ValueError):
                djen.fetch(djen.BASE)

    def test_503_once_retry_and_429_never_retry(self):
        fail503 = urllib.error.HTTPError(djen.BASE, 503, "unavailable", {}, None)
        with patch.object(djen, "open_official", side_effect=[fail503, Response(b'{"count":0,"items":[]}')]) as mock:
            self.assertEqual(djen.fetch(djen.BASE)["count"], 0)
            self.assertEqual(mock.call_count, 2)
        fail429 = urllib.error.HTTPError(djen.BASE, 429, "rate limit", {}, None)
        with patch.object(djen, "open_official", side_effect=fail429) as mock:
            with self.assertRaises(urllib.error.HTTPError):
                djen.fetch(djen.BASE)
            self.assertEqual(mock.call_count, 1)

    def test_redacted_output_and_invalid_response_no_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.json"
            with patch.object(djen, "open_official", return_value=Response(b'{"count":0,"items":[]}')):
                self.assertEqual(djen.main(["--numero", number(), "--output", str(out), "--redact"]), 0)
            self.assertNotIn(number(), out.read_text())
            out.unlink()
            with patch.object(djen, "open_official", return_value=Response(b'{"count":2,"items":[]}')):
                self.assertEqual(djen.main(["--numero", number(), "--output", str(out)]), 1)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
