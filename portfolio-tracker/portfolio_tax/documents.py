from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pdfplumber

from .local_ai import DEFAULT_MODEL, extract_tax_form


def _pdf_pages(path: Path) -> list[str]:
    with pdfplumber.open(path) as document:
        return [page.extract_text(x_tolerance=2, y_tolerance=3) or "" for page in document.pages]


def _render_pdf(path: Path, destination: Path, first_page: int, last_page: int) -> list[Path]:
    if not shutil.which("pdftoppm"):
        raise RuntimeError("Scanned PDF needs pdftoppm (install Poppler with: brew install poppler)")
    prefix = destination / "page"
    subprocess.run([
        "pdftoppm", "-f", str(first_page), "-l", str(last_page), "-r", "144", "-jpeg",
        str(path), str(prefix),
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return sorted(destination.glob("page-*.jpg"))


def extract_documents(
    directory: Path,
    cache_directory: Path,
    model: str = DEFAULT_MODEL,
    purpose: str = "source",
) -> list[dict[str, Any]]:
    cache_directory.mkdir(parents=True, exist_ok=True)
    paths = sorted({*directory.glob("*.pdf"), *directory.glob("*.PDF")}) if directory.exists() else []
    records: list[dict[str, Any]] = []
    for path in paths:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        cache_path = cache_directory / f"{path.stem}-{digest[:12]}.json"
        if cache_path.exists():
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            records.extend(cached if isinstance(cached, list) else [cached])
            continue
        pages = _pdf_pages(path)
        page_count = len(pages)
        extracted: list[dict[str, Any]] = []
        with tempfile.TemporaryDirectory(prefix="tax-document-") as temp:
            text_rich = sum(len(page.strip()) for page in pages) >= max(500, page_count * 150)
            if text_rich:
                chunks: list[tuple[int, int, str]] = []
                start, current = 1, ""
                for page_number, page_text in enumerate(pages, 1):
                    marked = f"\n\n--- PAGE {page_number} ---\n{page_text}"
                    if current and len(current) + len(marked) > 45000:
                        chunks.append((start, page_number - 1, current))
                        start, current = page_number, marked
                    else:
                        current += marked
                if current:
                    chunks.append((start, page_count, current))
                for first, last, text in chunks:
                    extracted.append(extract_tax_form(path.name, text, [], model, purpose))
                    extracted[-1]["source_pages"] = [first, last]
            else:
                for first in range(1, page_count + 1, 4):
                    last = min(first + 3, page_count)
                    chunk_dir = Path(temp) / f"pages-{first}-{last}"
                    chunk_dir.mkdir()
                    images = _render_pdf(path, chunk_dir, first, last)
                    extracted.append(extract_tax_form(path.name, "", images, model, purpose))
                    for field in extracted[-1].get("fields", []):
                        field["page"] = int(field["page"]) + first - 1
                    extracted[-1]["source_pages"] = [first, last]
        for record in extracted:
            record["source_file"] = path.name
            record["sha256"] = digest
            record["page_count"] = page_count
        cache_path.write_text(json.dumps(extracted, indent=2) + "\n", encoding="utf-8")
        records.extend(extracted)
    return records
