"""Two-stage text extraction from uploaded contract documents (.pdf and .txt).

Stage 1 (Fast Path): ``pypdf`` extracts any embedded text layer.
Stage 2 (OCR Fallback): When extracted PDF text is empty or below
``OCR_MIN_CHARS_PER_PAGE`` (50 chars/page), falls back to ``pypdfium2`` +
``pytesseract``. If system Tesseract is missing, reports ``OCR_UNAVAILABLE``
cleanly (or raises ``ContractValidationError(error_code="OCR_UNAVAILABLE")``
when ``raise_on_ocr_unavailable=True``).

All confidence calculations use Python ``decimal.Decimal`` (zero ``float``).
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
from typing import Literal

from app.core.config import RoundingMode
from app.core.exceptions import ContractValidationError
from app.utils.decimal_math import quantize_money

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 200
OCR_MIN_CHARS_PER_PAGE = 50
OCR_LOW_CONFIDENCE_THRESHOLD = Decimal("75.00")
ALLOWED = {".pdf": "application/pdf", ".txt": "text/plain"}


@dataclass(frozen=True)
class ExtractedText:
    pages: list[str]
    content_type: str
    extraction_method: Literal["text_layer", "ocr"] = "text_layer"
    ocr_confidence: Decimal | None = None
    ocr_status: Literal["NOT_NEEDED", "APPLIED", "NO_TEXT_FOUND", "OCR_UNAVAILABLE"] = "NOT_NEEDED"

    @property
    def has_text(self) -> bool:
        return any(p.strip() for p in self.pages)

    @property
    def page_count(self) -> int:
        return len(self.pages)


def _bad(msg: str, code: str = "DOCUMENT_INVALID", **details) -> ContractValidationError:
    return ContractValidationError(msg, error_code=code, details=details)


def _extract_pdf_via_ocr(data: bytes) -> tuple[list[str], Decimal | None]:
    """Render PDF pages via pypdfium2 and run Tesseract OCR via pytesseract."""
    try:
        import pypdfium2 as pdfium  # type: ignore[import-untyped]
        import pytesseract  # type: ignore[import-untyped]
    except ImportError as exc:
        raise ContractValidationError(
            "OCR dependencies (pypdfium2 / pytesseract) are unavailable.",
            error_code="OCR_UNAVAILABLE",
        ) from exc

    tesseract_missing_exc = getattr(pytesseract, "TesseractNotFoundError", OSError)

    pdf = pdfium.PdfDocument(data)
    ocr_pages: list[str] = []
    conf_values: list[Decimal] = []

    try:
        for idx in range(len(pdf)):
            page = pdf[idx]
            bitmap = page.render(scale=2)
            pil_image = bitmap.to_pil()
            try:
                ocr_dict = pytesseract.image_to_data(
                    pil_image, output_type=pytesseract.Output.DICT
                )
                words: list[str] = []
                texts = ocr_dict.get("text") or []
                confs = ocr_dict.get("conf") or []
                for tok, raw_conf in zip(texts, confs):
                    tok_str = str(tok).strip()
                    if tok_str:
                        words.append(tok_str)
                    try:
                        conf_dec = Decimal(str(raw_conf))
                        if conf_dec >= Decimal("0"):
                            conf_values.append(conf_dec)
                    except (InvalidOperation, ValueError):
                        pass
                page_text = " ".join(words).strip()
                if not page_text:
                    page_text = (pytesseract.image_to_string(pil_image) or "").strip()
                ocr_pages.append(page_text)
            except tesseract_missing_exc as exc:
                raise ContractValidationError(
                    "System Tesseract binary is not installed; OCR fallback is unavailable.",
                    error_code="OCR_UNAVAILABLE",
                ) from exc
            except OSError as exc:
                raise ContractValidationError(
                    "System Tesseract binary could not be executed; OCR fallback is unavailable.",
                    error_code="OCR_UNAVAILABLE",
                ) from exc
            finally:
                page.close()
    finally:
        pdf.close()

    mean_conf: Decimal | None = None
    if conf_values:
        with localcontext() as ctx:
            ctx.prec = 18
            ctx.rounding = ROUND_HALF_EVEN
            avg = sum(conf_values, Decimal("0")) / Decimal(len(conf_values))
        mean_conf = quantize_money(avg, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)

    return ocr_pages, mean_conf


def extract_text(
    filename: str,
    data: bytes,
    *,
    min_chars_per_page: int = OCR_MIN_CHARS_PER_PAGE,
    raise_on_ocr_unavailable: bool = False,
) -> ExtractedText:
    """Two-stage extraction for .txt and .pdf documents."""
    if not data:
        raise _bad("The file is empty.")
    if len(data) > MAX_BYTES:
        raise _bad(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.", "DOCUMENT_TOO_LARGE")
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED:
        raise _bad(
            "Only text-layer or scanned PDF (.pdf) and plain text (.txt) documents are supported.",
            "DOCUMENT_TYPE_UNSUPPORTED",
            allowed=sorted(ALLOWED),
        )
    if ext == ".txt":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise _bad("Text documents must be UTF-8.") from exc
        if b"\x00" in data:
            raise _bad("This does not look like a text file.")
        return ExtractedText(
            pages=_paginate(text),
            content_type=ALLOWED[ext],
            extraction_method="text_layer",
            ocr_confidence=None,
            ocr_status="NOT_NEEDED",
        )

    if not data.startswith(b"%PDF-"):
        raise _bad("The file does not start like a PDF.")

    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise _bad(
                "Encrypted PDFs are not supported. Remove the password and upload again.",
                "DOCUMENT_ENCRYPTED",
            )
        if len(reader.pages) > MAX_PAGES:
            raise _bad(f"More than {MAX_PAGES} pages.", "DOCUMENT_TOO_LARGE")
        pages = [(p.extract_text() or "") for p in reader.pages]
    except ContractValidationError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError, OSError) as exc:
        raise _bad("The PDF could not be read.", "DOCUMENT_UNREADABLE") from exc

    total_chars = sum(len(p.strip()) for p in pages)
    page_count = max(1, len(pages))
    needs_ocr = total_chars == 0 or (total_chars // page_count) < min_chars_per_page

    if not needs_ocr:
        return ExtractedText(
            pages=pages,
            content_type=ALLOWED[ext],
            extraction_method="text_layer",
            ocr_confidence=None,
            ocr_status="NOT_NEEDED",
        )

    # Stage 2: OCR Fallback
    try:
        ocr_pages, ocr_conf = _extract_pdf_via_ocr(data)
    except ContractValidationError as exc:
        if exc.error_code == "OCR_UNAVAILABLE":
            if raise_on_ocr_unavailable and total_chars == 0:
                raise
            return ExtractedText(
                pages=pages,
                content_type=ALLOWED[ext],
                extraction_method="text_layer",
                ocr_confidence=None,
                ocr_status="OCR_UNAVAILABLE",
            )
        raise

    ocr_total_chars = sum(len(p.strip()) for p in ocr_pages)
    if ocr_total_chars > total_chars:
        return ExtractedText(
            pages=ocr_pages,
            content_type=ALLOWED[ext],
            extraction_method="ocr",
            ocr_confidence=ocr_conf,
            ocr_status="APPLIED",
        )

    if total_chars > 0:
        return ExtractedText(
            pages=pages,
            content_type=ALLOWED[ext],
            extraction_method="text_layer",
            ocr_confidence=None,
            ocr_status="NOT_NEEDED",
        )

    return ExtractedText(
        pages=ocr_pages,
        content_type=ALLOWED[ext],
        extraction_method="ocr",
        ocr_confidence=ocr_conf,
        ocr_status="NO_TEXT_FOUND",
    )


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
