import re
from pathlib import Path

from pypdf import PdfReader


def extract_pdf_text(pdf_path: str) -> dict:
    path = Path(pdf_path)
    reader = PdfReader(str(path))
    pages = []
    for idx, page in enumerate(reader.pages, start=1):
        text = re.sub(r"\s+", " ", page.extract_text() or "").strip()
        pages.append({"page": idx, "text": text})

    full_text = "\n".join(p["text"] for p in pages if p["text"])
    if not full_text.strip():
        raise ValueError("No extractable text found in PDF. Phase-1 supports text-based PDFs only.")

    return {
        "page_count": len(pages),
        "pages": pages,
        "full_text": full_text,
    }
