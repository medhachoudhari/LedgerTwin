"""Text extraction from uploaded contract documents (text-layer PDF or plain text only).

No OCR: a scanned PDF without a text layer yields no text and is reported as such, never guessed at.
"""

import io
from dataclasses import dataclass

from app.core.exceptions import ContractValidationError

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 200
ALLOWED = {".pdf": "application/pdf", ".txt": "text/plain"}


@dataclass(frozen=True)
class ExtractedText:
    pages: list[str]
    content_type: str

    @property
    def has_text(self) -> bool:
        return any(p.strip() for p in self.pages)


def _bad(msg: str, code: str = "DOCUMENT_INVALID", **details) -> ContractValidationError:
    return ContractValidationError(msg, error_code=code, details=details)


def extract_text(filename: str, data: bytes) -> ExtractedText:
    if not data:
        raise _bad("The file is empty.")
    if len(data) > MAX_BYTES:
        raise _bad(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.", "DOCUMENT_TOO_LARGE")
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED:
        raise _bad("Only text-layer PDF (.pdf) and plain text (.txt) documents are supported.", "DOCUMENT_TYPE_UNSUPPORTED", allowed=sorted(ALLOWED))
    if ext == ".txt":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise _bad("Text documents must be UTF-8.") from exc
        if b"\x00" in data:
            raise _bad("This does not look like a text file.")
        # One "page" per form feed, otherwise per ~3,000 characters on line boundaries, so provenance stays pinpointed.
        return ExtractedText(_paginate(text), ALLOWED[ext])
    if not data.startswith(b"%PDF-"):
        raise _bad("The file does not start like a PDF.")
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise _bad("Encrypted PDFs are not supported. Remove the password and upload again.", "DOCUMENT_ENCRYPTED")
        if len(reader.pages) > MAX_PAGES:
            raise _bad(f"More than {MAX_PAGES} pages.", "DOCUMENT_TOO_LARGE")
        pages = [(p.extract_text() or "") for p in reader.pages]
    except ContractValidationError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError, OSError) as exc:
        raise _bad("The PDF could not be read.", "DOCUMENT_UNREADABLE") from exc
    return ExtractedText(pages, ALLOWED[ext])


def _paginate(text: str) -> list[str]:
    if "\f" in text:
        return text.split("\f")
    pages, cur = [], []
    size = 0
    for line in text.splitlines(keepends=True):
        cur.append(line)
        size += len(line)
        if size >= 3000:
            pages.append("".join(cur))
            cur, size = [], 0
    if cur or not pages:
        pages.append("".join(cur))
    return pages
