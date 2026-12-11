"""Offline, synthetic-only regression tests for the personal legal scripts."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reportlab.pdfgen import canvas

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))


def valid_number():
    base = "000000120268260001"  # sequence/year/branch/tribunal/origin; synthetic
    dv = 98 - int(base + "00") % 97
    return base[:7] + f"{dv:02d}" + base[7:]


class ScriptsTest(unittest.TestCase):
    def test_ingest_keeps_evidence_local_and_stdout_empty(self):
        with tempfile.TemporaryDirectory(dir=SCRIPTS / "tests") as tmp:
            pdf = Path(tmp) / "synthetic.pdf"
            output = Path(tmp) / "evidence.json"
            c = canvas.Canvas(str(pdf))
            c.drawString(72, 720, "SYNTHETIC LOCAL PAGE")
            c.showPage()
            c.showPage()
            c.save()
            result = subprocess.run([sys.executable, str(SCRIPTS / "ingest_pdf.py"), str(pdf), "--output", str(output)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")
            evidence = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(evidence["sha256"], hashlib.sha256(pdf.read_bytes()).hexdigest())
            self.assertEqual(evidence["pages"][0]["text"].strip(), "SYNTHETIC LOCAL PAGE")
            self.assertEqual(evidence["pages"][1]["status"], "blank")
            self.assertEqual(evidence["pages"][1]["kind"], "blank")
            self.assertEqual(evidence["ocr_pending_pages"], [])
            self.assertEqual(evidence["status"], "complete")

    def test_ingest_text_only_succeeds(self):
        with tempfile.TemporaryDirectory(dir=SCRIPTS / "tests") as tmp:
            pdf = Path(tmp) / "synthetic.pdf"
            out = Path(tmp) / "evidence.json"
            c = canvas.Canvas(str(pdf))
            c.drawString(72, 720, "SYNTHETIC")
            c.save()
            result = subprocess.run([sys.executable, str(SCRIPTS / "ingest_pdf.py"), str(pdf), "--output", str(out)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertEqual(json.loads(out.read_text())["status"], "complete")

    def test_datajud_dry_run_never_needs_network_or_key(self):
        import datajud
        with tempfile.TemporaryDirectory(dir=SCRIPTS / "tests") as tmp, patch("urllib.request.urlopen", side_effect=AssertionError("network called")):
            out = Path(tmp) / "request.json"
            result = datajud.main(["--alias", "tjsp", "--numero", valid_number(), "--output", str(out), "--dry-run"])
            self.assertEqual(result, 0)
            request = json.loads(out.read_text())
            self.assertEqual(request["url"], "https://api-publica.datajud.cnj.jus.br/api_publica_tjsp/_search")
            self.assertEqual(request["body"], {"query": {"term": {"numeroProcesso": valid_number()}}})
            self.assertNotIn("authorization", json.dumps(request).lower())

    def test_datajud_rejects_bad_alias_and_check_digit_without_file(self):
        import datajud
        with tempfile.TemporaryDirectory(dir=SCRIPTS / "tests") as tmp:
            out = Path(tmp) / "out.json"
            for alias, number in [("inventado", valid_number()), ("tjsp", valid_number()[:7] + "00" + valid_number()[9:]), ("tjsp", "0000001-00.2026.8.26.0001x")]:
                with self.subTest(alias=alias, number=number):
                    self.assertNotEqual(datajud.main(["--alias", alias, "--numero", number, "--output", str(out), "--dry-run"]), 0)
                    self.assertFalse(out.exists())

    def test_datajud_live_posts_only_number_to_official_host(self):
        import datajud
        class Response:
            def __init__(self, body):
                self.body = body
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, *args):
                return self.body
        with tempfile.TemporaryDirectory(dir=SCRIPTS / "tests") as tmp:
            out = Path(tmp) / "response.json"
            calls = []
            def fake_open(request, timeout=0):
                calls.append(request)
                if len(calls) == 1:
                    self.assertEqual(request.full_url, "https://datajud-wiki.cnj.jus.br/api-publica/acesso/")
                    return Response(b'<strong>APIKey atual</strong>:<ul><li>Authorization: APIKey <strong>synthetic-public-key</strong>')
                self.assertEqual(request.full_url, "https://api-publica.datajud.cnj.jus.br/api_publica_tjsp/_search")
                self.assertEqual(request.get_method(), "POST")
                self.assertEqual(json.loads(request.data), {"query": {"term": {"numeroProcesso": valid_number()}}})
                self.assertEqual(request.get_header("Authorization"), "APIKey synthetic-public-key")
                return Response(b'{"hits":{"hits":[]}}')
            with patch("urllib.request.urlopen", side_effect=fake_open):
                self.assertEqual(datajud.main(["--alias", "tjsp", "--numero", valid_number(), "--output", str(out)]), 0)
            self.assertEqual(len(calls), 2)
            self.assertEqual(json.loads(out.read_text())["response"], {"hits": {"hits": []}})
            self.assertNotIn("synthetic-public-key", out.read_text())


if __name__ == "__main__":
    unittest.main()
