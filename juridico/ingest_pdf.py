#!/usr/bin/env python3
"""Extract local PDF evidence per physical page; never perform OCR or network I/O."""
import argparse
import hashlib
import json
import math
import os
import sys
import tempfile
from pathlib import Path

from pypdf import PdfReader
from pypdf.generic import ContentStream


# Operators with no visible output. Unknown painting or forms require manual review.
INERT = {b"q", b"Q", b"cm", b"BT", b"ET", b"Tf", b"Tc", b"Tw", b"Tz",
         b"TL", b"Tr", b"Ts", b"Td", b"TD", b"Tm", b"T*", b"w", b"J", b"j",
         b"M", b"d", b"ri", b"i", b"gs", b"CS", b"cs", b"SC", b"SCN",
         b"sc", b"scn", b"G", b"g", b"RG", b"rg", b"K", b"k", b"m", b"l",
         b"c", b"v", b"y", b"h", b"re", b"n", b"W", b"W*", b"BMC", b"BDC",
         b"EMC", b"MP", b"DP", b"BX", b"EX"}
TEXT_SHOW = {b"Tj", b"TJ", b"'", b'"'}


def save_private(path, document):
    path = Path(path)
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
        raise ValueError("output path must not contain symlinks")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temp = tempfile.mkstemp(prefix=".evidence-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(document, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def image_area(matrix, box):
    """Upper bound of one transformed unit image's area inside the crop box."""
    a, b, c, d, e, f = matrix
    if not all(math.isfinite(value) for value in matrix):
        return None
    points = [(e, f), (a + e, b + f), (c + e, d + f),
              (a + c + e, b + d + f)]
    left, bottom, right, top = box
    width = max(0, min(right, max(x for x, _ in points)) -
                max(left, min(x for x, _ in points)))
    height = max(0, min(top, max(y for _, y in points)) -
                 max(bottom, min(y for _, y in points)))
    return width * height


def page_signals(page, reader):
    """Inspect painting instructions and bound image footprint conservatively."""
    image = shown = unknown = large_image = False
    contents = page.get_contents()
    if contents is None:
        return image, shown, unknown, large_image
    box = tuple(float(value) for value in page.cropbox)
    page_area = (box[2] - box[0]) * (box[3] - box[1])
    if not math.isfinite(page_area) or page_area <= 0:
        unknown = True
    matrix = (1., 0., 0., 1., 0., 0.)
    stack = []
    painted_area = 0
    for operands, operator in ContentStream(contents, reader).operations:
        obj = None
        if operator == b"q":
            stack.append(matrix)
        elif operator == b"Q":
            if stack:
                matrix = stack.pop()
            else:
                unknown = True
        elif operator == b"cm":
            try:
                a, b, c, d, e, f = (float(value) for value in operands)
                x, y, z, w, u, v = matrix
                matrix = (x*a+z*b, y*a+w*b, x*c+z*d, y*c+w*d,
                          x*e+z*f+u, y*e+w*f+v)
            except (TypeError, ValueError):
                unknown = True
        elif operator == b"INLINE IMAGE":
            image = True
        elif operator == b"Do":
            resources = page.get("/Resources")
            resources = resources.get_object() if resources else {}
            objects = resources.get("/XObject", {})
            objects = objects.get_object() if hasattr(objects, "get_object") else objects
            obj = objects.get(operands[0]) if operands and objects else None
            if obj is None:
                unknown = True
            elif obj.get_object().get("/Subtype") == "/Image":
                image = True
            else:  # A Form may paint text, images, or both: do not infer its contents.
                unknown = True
        elif operator in TEXT_SHOW:
            shown = True
        elif operator not in INERT:
            unknown = True
        if (operator == b"INLINE IMAGE" or
                (operator == b"Do" and obj is not None and
                 obj.get_object().get("/Subtype") == "/Image")):
            area = image_area(matrix, box) if page_area > 0 else None
            if area is None:
                unknown = True
            else:
                # Summing upper bounds errs toward review, including tiled scans.
                painted_area += area
                if painted_area >= page_area * 0.2:
                    large_image = True
    if stack:
        unknown = True
    return image, shown, unknown, large_image


def classify(text, image, shown, unknown, large_image=False):
    if unknown or (text.strip() and large_image):
        return "review_required"
    if text.strip():
        return "mixed" if image else "text_extracted"
    if image or shown:
        return "ocr_pending"
    return "blank"


def ingest(pdf, output, tables=False):
    pdf = Path(pdf)
    output = Path(output)
    if pdf.is_symlink() or not pdf.is_file() or pdf.suffix.lower() != ".pdf":
        raise ValueError("input must be a local, non-symlink PDF file")
    if pdf.resolve() == output.resolve():
        raise ValueError("output must differ from input")
    digest = hashlib.sha256()
    with pdf.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    reader = PdfReader(str(pdf), strict=True)
    if reader.is_encrypted:
        raise ValueError("encrypted PDF is not supported")
    pages = []
    for index, page in enumerate(reader.pages, 1):
        text = page.extract_text() or ""
        image, shown, unknown, large_image = page_signals(page, reader)
        status = classify(text, image, shown, unknown, large_image)
        kind = ("uncertain" if unknown else "mixed" if text.strip() and image else
                "text" if text.strip() else "image_only" if image else
                "text_defective" if shown else "blank")
        pages.append({"page": index, "status": status, "kind": kind, "text": text})
    if tables:
        try:
            import pdfplumber
        except ImportError as exc:
            raise ValueError("--tables requires local pdfplumber") from exc
        with pdfplumber.open(str(pdf)) as document:
            if len(document.pages) != len(pages):
                raise ValueError("table page count differs from PDF page count")
            for entry, page in zip(pages, document.pages):
                entry["tables"] = []
                if not entry["text"].strip():
                    continue
                for index, rows in enumerate(page.extract_tables(), 1):
                    entry["tables"].append({"page": entry["page"], "table": index, "rows": rows})
    pending = [entry["page"] for entry in pages if entry["status"] == "ocr_pending"]
    review = [entry["page"] for entry in pages if entry["status"] == "review_required"]
    status = "review_required" if review else ("ocr_pending" if pending else "complete")
    save_private(output, {"source": str(pdf.resolve()), "sha256": digest.hexdigest(),
                          "page_count": len(pages), "status": status,
                          "ocr_pending_pages": pending, "review_required_pages": review,
                          "pages": pages})
    return 2 if pending or review else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", help="local PDF; never uploaded")
    parser.add_argument("--output", required=True, help="private local JSON evidence path")
    parser.add_argument("--tables", action="store_true", help="extract local tables with pdfplumber")
    args = parser.parse_args(argv)
    try:
        return ingest(args.pdf, args.output, tables=args.tables)
    except Exception as exc:
        # Library exceptions may contain document content; do not echo them.
        print("PDF ingest failed (" + type(exc).__name__ + ")", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
