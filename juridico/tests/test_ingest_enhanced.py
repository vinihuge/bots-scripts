"""Synthetic, offline regression coverage for conservative legal PDF ingest."""
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import ingest_pdf


class IngestEnhancedTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=SCRIPTS / "tests")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pdf = self.root / "synthetic.pdf"
        self.output = self.root / "evidence.json"

    def run_cli(self, *extra):
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONHOME", None)
        return subprocess.run([sys.executable, str(SCRIPTS / "ingest_pdf.py"),
                               str(self.pdf), "--output", str(self.output), *extra],
                              capture_output=True, text=True, env=env)

    def make_pages(self):
        picture = Image.new("RGB", (20, 20), "red")
        picture_bytes = io.BytesIO()
        picture.save(picture_bytes, format="PNG")
        picture_bytes.seek(0)
        image = ImageReader(picture_bytes)
        c = canvas.Canvas(str(self.pdf))
        c.drawString(72, 720, "TEXT PAGE")
        c.showPage()
        c.drawImage(image, 72, 600)
        c.showPage()
        c.drawString(72, 720, "MIXED PAGE")
        c.drawImage(image, 72, 600)
        c.showPage()
        c.showPage()
        c.save()

    def test_four_page_classes_and_private_provenance(self):
        self.make_pages()
        result = self.run_cli()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        evidence = json.loads(self.output.read_text())
        self.assertEqual(evidence["sha256"], hashlib.sha256(self.pdf.read_bytes()).hexdigest())
        self.assertEqual(evidence["page_count"], 4)
        self.assertEqual([p["page"] for p in evidence["pages"]], [1, 2, 3, 4])
        self.assertEqual([p["status"] for p in evidence["pages"]],
                         ["text_extracted", "ocr_pending", "mixed", "blank"])
        self.assertEqual([p["kind"] for p in evidence["pages"]],
                         ["text", "image_only", "mixed", "blank"])
        self.assertEqual(evidence["ocr_pending_pages"], [2])
        self.assertEqual(evidence["review_required_pages"], [])
        self.assertEqual(os.stat(self.output).st_mode & 0o777, 0o600)

    def test_full_page_raster_with_short_text_header_requires_review(self):
        picture = Image.new("RGB", (120, 160), "white")
        image_bytes = io.BytesIO()
        picture.save(image_bytes, format="PNG")
        image_bytes.seek(0)
        c = canvas.Canvas(str(self.pdf), pagesize=(612, 792))
        c.drawImage(ImageReader(image_bytes), 0, 0, width=612, height=750)
        c.drawString(72, 765, "SHORT HEADER")
        c.save()
        result = self.run_cli()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        evidence = json.loads(self.output.read_text())
        self.assertEqual(evidence["sha256"], hashlib.sha256(self.pdf.read_bytes()).hexdigest())
        self.assertEqual(evidence["status"], "review_required")
        self.assertEqual(evidence["review_required_pages"], [1])
        self.assertEqual(evidence["ocr_pending_pages"], [])
        self.assertEqual(evidence["pages"][0]["kind"], "mixed")
        self.assertEqual(evidence["pages"][0]["status"], "review_required")
        self.assertIn("SHORT HEADER", evidence["pages"][0]["text"])
        self.assertEqual(os.stat(self.output).st_mode & 0o777, 0o600)

    def test_small_logo_with_body_text_remains_mixed(self):
        image = Image.new("RGB", (20, 20), "blue")
        data = io.BytesIO()
        image.save(data, format="PNG")
        data.seek(0)
        c = canvas.Canvas(str(self.pdf), pagesize=(612, 792))
        c.drawImage(ImageReader(data), 40, 730, width=30, height=30)
        for line in range(16):
            c.drawString(72, 690 - line * 28, "BODY TEXT")
        c.save()
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        evidence = json.loads(self.output.read_text())
        self.assertEqual(evidence["status"], "complete")
        self.assertEqual(evidence["pages"][0]["status"], "mixed")
        self.assertEqual(evidence["pages"][0]["kind"], "mixed")
        self.assertEqual(evidence["review_required_pages"], [])

    def test_tiled_raster_with_header_requires_review(self):
        image = Image.new("RGB", (30, 30), "green")
        data = io.BytesIO()
        image.save(data, format="PNG")
        data.seek(0)
        c = canvas.Canvas(str(self.pdf), pagesize=(612, 792))
        for x in (0, 204, 408):
            for y in (0, 240, 480):
                c.drawImage(ImageReader(data), x, y, width=204, height=240)
        c.drawString(72, 760, "HEADER")
        c.save()
        result = self.run_cli()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        evidence = json.loads(self.output.read_text())
        self.assertEqual(evidence["pages"][0]["status"], "review_required")
        self.assertEqual(evidence["review_required_pages"], [1])

    def test_defective_text_layer_requires_ocr_but_blank_does_not(self):
        writer = PdfWriter()
        page = writer.add_blank_page(width=612, height=792)
        stream = DecodedStreamObject()
        stream.set_data(b"BT () Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
        writer.add_blank_page(width=612, height=792)
        with self.pdf.open("wb") as f:
            writer.write(f)
        self.assertEqual(self.run_cli().returncode, 2)
        evidence = json.loads(self.output.read_text())
        self.assertEqual([p["status"] for p in evidence["pages"]], ["ocr_pending", "blank"])
        self.assertEqual(evidence["ocr_pending_pages"], [1])

    def test_unknown_visible_content_fails_closed_without_ocr_guess(self):
        writer = PdfWriter()
        page = writer.add_blank_page(width=612, height=792)
        stream = DecodedStreamObject()
        stream.set_data(b"0 0 100 100 re f")
        page[NameObject("/Contents")] = writer._add_object(stream)
        with self.pdf.open("wb") as f:
            writer.write(f)
        self.assertEqual(self.run_cli().returncode, 2)
        evidence = json.loads(self.output.read_text())
        self.assertEqual(evidence["pages"][0]["status"], "review_required")
        self.assertEqual(evidence["review_required_pages"], [1])
        self.assertEqual(evidence["ocr_pending_pages"], [])

    def test_tables_with_physical_page_provenance(self):
        c = canvas.Canvas(str(self.pdf))
        c.drawString(72, 720, "A")
        c.drawString(200, 720, "B")
        for x in (65, 170, 250):
            c.line(x, 700, x, 745)
        for y in (700, 745):
            c.line(65, y, 250, y)
        c.save()
        result = self.run_cli("--tables")
        self.assertEqual(result.returncode, 2, result.stderr)  # vector rulings need review
        entry = json.loads(self.output.read_text())["pages"][0]
        self.assertEqual(entry["status"], "review_required")
        self.assertEqual(entry["tables"][0]["page"], 1)
        self.assertEqual(entry["tables"][0]["table"], 1)
        self.assertEqual(entry["tables"][0]["rows"][0], ["A", "B"])

    def test_optional_tables_failure_does_not_write_partial_evidence(self):
        self.make_pages()
        with patch.dict(sys.modules, {"pdfplumber": None}):
            with self.assertRaises(ValueError):
                ingest_pdf.ingest(self.pdf, self.output, tables=True)
        self.assertFalse(self.output.exists())

    def test_rejects_symlink_output_and_encrypted_input(self):
        self.make_pages()
        destination = self.root / "other.json"
        self.output.symlink_to(destination)
        self.assertEqual(self.run_cli().returncode, 1)
        self.assertFalse(destination.exists())
        self.output.unlink()
        writer = PdfWriter()
        writer.append(str(self.pdf))
        writer.encrypt("synthetic")
        with self.pdf.open("wb") as f:
            writer.write(f)
        self.assertEqual(self.run_cli().returncode, 1)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
