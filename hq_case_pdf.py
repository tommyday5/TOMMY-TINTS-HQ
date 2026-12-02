"""Bounded text-only PDF preview in a short-lived subprocess. No OCR or persistence."""
import io
import json
import re
import resource
import sys

MAX_BYTES = 2 * 1024 * 1024
MAX_PAGES = 20
PAGE_CHARS = 10_000
DISPLAY_CHARS = 1_300
TERMS = re.compile(r"(?i)\b(clause|schedule|interest|fee|charges?|charges?able|termination|notice|deadline|payment|balance|total|signature|guarantee|vat)\b")


def extract(raw, term=""):
    from pypdf import PdfReader
    if not raw.startswith(b"%PDF-") or len(raw) > MAX_BYTES:
        raise ValueError("Choose a PDF no larger than 2 MB.")
    pdf = PdfReader(io.BytesIO(raw), strict=True)
    if pdf.is_encrypted:
        raise ValueError("Password-protected PDF: supply an unlocked copy if appropriate.")
    count = len(pdf.pages)
    if not 1 <= count <= MAX_PAGES:
        raise ValueError("Choose a PDF with 1–20 pages. Split longer files into separate sections.")
    results, empty, limited, hits = [], [], [], 0
    keyword = re.compile(re.escape(term), re.I) if term else TERMS
    for index, page in enumerate(pdf.pages, 1):
        text = " ".join((page.extract_text() or "").split())
        if not text:
            empty.append(index)
            continue
        if len(text) > PAGE_CHARS:
            limited.append(index)
        text = text[:PAGE_CHARS]
        match = keyword.search(text)
        if not match and term:
            continue
        if match:
            hits += 1
        start = max(0, match.start() - 210) if match else 0
        results.append({"page": index, "excerpt": text[start:start + DISPLAY_CHARS],
                        "excerpt_only": start > 0 or len(text) > DISPLAY_CHARS, "matched": bool(match)})
    return {"pages": results, "page_count": count, "empty_pages": empty,
            "limited_pages": limited, "match_count": hits}


def main():
    resource.setrlimit(resource.RLIMIT_AS, (256 * 1024**2,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
    raw = sys.stdin.buffer.read(MAX_BYTES + 1)
    try:
        print(json.dumps(extract(raw, sys.argv[1] if len(sys.argv) > 1 else "")))
    except ValueError as error:
        message = str(error)
        if not message.startswith(("Choose a PDF", "Password-protected PDF")):
            message = "The PDF could not be read. Check the file or provide the relevant text separately."
        print(json.dumps({"error": message}))
    except Exception:
        print(json.dumps({"error": "The PDF could not be read. Check the file or provide the relevant text separately."}))


if __name__ == "__main__":
    main()
