"""Mocked unit & API tests for Two-Stage PDF Extraction (Text-Layer + OCR Fallback)."""

from decimal import Decimal
import io
from pathlib import Path
import sys
from types import SimpleNamespace

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect

from app.core.config import Settings
from app.core.exceptions import ContractValidationError
from app.database.schema import schema_drift
from app.database.session import create_db_engine
from app.services.documents import text as text_mod
from app.services.documents.text import extract_text
from tests.test_documents import CONTRACT, CID, make_pdf


def _install_fake_ocr(monkeypatch, pages_words: list[tuple[list[str], list[int | str]]]) -> None:
    """Install lightweight fake pypdfium2 + pytesseract modules for CI/local runs without Tesseract."""

    class _FakeBitmap:
        def to_pil(self):
            return object()

    class _FakePage:
        def __init__(self, idx: int) -> None:
            self.idx = idx

        def render(self, scale: int = 2):
            return _FakeBitmap()

        def close(self) -> None:
            pass

    class _FakePdfDoc:
        def __init__(self, data: bytes) -> None:
            self.data = data

        def __len__(self) -> int:
            return len(pages_words)

        def __getitem__(self, idx: int) -> _FakePage:
            return _FakePage(idx)

        def close(self) -> None:
            pass

    call_idx = {"n": 0}

    class _TesseractMissing(RuntimeError):
        pass

    def _image_to_data(_img, output_type=None):
        words, confs = pages_words[call_idx["n"]]
        call_idx["n"] += 1
        return {"text": words, "conf": confs}

    fake_pdfium = SimpleNamespace(PdfDocument=_FakePdfDoc)
    fake_pytesseract = SimpleNamespace(
        Output=SimpleNamespace(DICT="dict"),
        TesseractNotFoundError=_TesseractMissing,
        image_to_data=_image_to_data,
        image_to_string=lambda _img: "",
    )
    monkeypatch.setitem(sys.modules, "pypdfium2", fake_pdfium)
    monkeypatch.setitem(sys.modules, "pytesseract", fake_pytesseract)


def test_stage1_text_layer_fast_path_skips_ocr(monkeypatch) -> None:
    # Ensure Stage 2 is never called when Stage 1 exceeds 50 chars/page.
    def _should_not_run(_data: bytes):
        raise AssertionError("OCR should not run on rich text-layer PDF")

    monkeypatch.setattr(text_mod, "_extract_pdf_via_ocr", _should_not_run)

    rich_pdf = make_pdf(
        [
            [
                "1.1 Sanctioned amount: Rs. 50,00,000.00 for a tenure of 20 years.",
                "2.1 The rate of interest is linked to RBI Repo Rate plus a spread of 2.75% per annum.",
            ]
        ]
    )
    res = extract_text("rich.pdf", rich_pdf)
    assert res.extraction_method == "text_layer"
    assert res.ocr_status == "NOT_NEEDED"
    assert res.ocr_confidence is None
    assert res.page_count == 1
    assert res.has_text is True


def test_stage2_ocr_fallback_extracts_scanned_pdf_and_computes_decimal_confidence(monkeypatch) -> None:
    _install_fake_ocr(
        monkeypatch,
        [
            (
                "1.1 Sanctioned amount: Rs. 50,00,000.00 for a tenure of 20 years. 2.1 A spread of 2.75% applies.".split(),
                [92, 85, 88, 90, 91, 86, 89, 87, 94, 88, 85, 90, 86, 88, 89, 91, 84],
            )
        ],
    )
    scanned_pdf = make_pdf([[""]])
    res = extract_text("scanned_kfs.pdf", scanned_pdf)
    assert res.extraction_method == "ocr"
    assert res.ocr_status == "APPLIED"
    assert isinstance(res.ocr_confidence, Decimal)
    assert res.ocr_confidence == Decimal("88.41")
    assert res.page_count == 1
    assert "spread of 2.75%" in res.pages[0]


def test_ocr_unavailable_raises_clean_error_when_required_and_degrades_gracefully_otherwise(
    monkeypatch, client: TestClient
) -> None:
    class _TesseractMissing(RuntimeError):
        pass

    class _FakePage:
        def render(self, scale: int = 2):
            return SimpleNamespace(to_pil=lambda: object())

        def close(self) -> None:
            pass

    class _FakePdfDoc:
        def __init__(self, _data: bytes) -> None:
            pass

        def __len__(self) -> int:
            return 1

        def __getitem__(self, _idx: int):
            return _FakePage()

        def close(self) -> None:
            pass

    def _raise_missing(_img, output_type=None):
        raise _TesseractMissing("tesseract is not installed or not in PATH")

    monkeypatch.setitem(sys.modules, "pypdfium2", SimpleNamespace(PdfDocument=_FakePdfDoc))
    monkeypatch.setitem(
        sys.modules,
        "pytesseract",
        SimpleNamespace(
            Output=SimpleNamespace(DICT="dict"),
            TesseractNotFoundError=_TesseractMissing,
            image_to_data=_raise_missing,
            image_to_string=lambda _img: "",
        ),
    )

    scanned_pdf = make_pdf([[""]])

    with pytest.raises(ContractValidationError) as exc:
        extract_text("scan.pdf", scanned_pdf, raise_on_ocr_unavailable=True)
    assert exc.value.error_code == "OCR_UNAVAILABLE"

    assert client.post("/api/v1/contracts", json=CONTRACT).status_code == 201

    # With require_ocr=true on upload endpoint, returns 422 OCR_UNAVAILABLE.
    r_req = client.post(
        f"/api/v1/contracts/{CID}/documents",
        data={"doc_type": "SANCTION_LETTER", "require_ocr": "true"},
        files={"file": ("scan.pdf", io.BytesIO(scanned_pdf), "application/pdf")},
    )
    assert r_req.status_code == 422
    assert r_req.json()["error_code"] == "OCR_UNAVAILABLE"

    # Default upload degrades gracefully without guessing terms.
    r_def = client.post(
        f"/api/v1/contracts/{CID}/documents",
        data={"doc_type": "SANCTION_LETTER"},
        files={"file": ("scan.pdf", io.BytesIO(scanned_pdf), "application/pdf")},
    )
    assert r_def.status_code == 201
    doc = r_def.json()
    assert doc["text_status"] == "NO_TEXT_LAYER"
    assert doc["ocr_status"] == "OCR_UNAVAILABLE"
    assert "OCR_UNAVAILABLE" in doc["parsing"]


def test_scanned_pdf_upload_returns_ocr_metadata_and_flags_review_required(
    monkeypatch, client: TestClient
) -> None:
    # Simulate low-confidence OCR (< 75%) on a scanned sanction letter.
    _install_fake_ocr(
        monkeypatch,
        [
            (
                "1.1 Sanctioned amount: Rs. 50,00,000.00 for a tenure of 20 years. 2.1 A spread of 2.75% applies.".split(),
                [60, 65, 62, 70, 58, 64, 66, 61, 63, 62, 65, 68, 60, 59, 64, 67, 63],
            )
        ],
    )
    assert client.post("/api/v1/contracts", json=CONTRACT).status_code == 201

    r = client.post(
        f"/api/v1/contracts/{CID}/documents",
        data={"doc_type": "SANCTION_LETTER"},
        files={"file": ("scanned_sanction.pdf", io.BytesIO(make_pdf([[""]])), "application/pdf")},
    )
    assert r.status_code == 201
    doc = r.json()
    assert doc["text_status"] == "TEXT_EXTRACTED"
    assert doc["extraction_method"] == "ocr"
    assert doc["page_count"] == 1
    assert Decimal(doc["ocr_confidence"]) < Decimal("75.00")
    assert doc["review_status"] == "REVIEW_REQUIRED"
    assert len(doc["proposals"]) >= 2
    assert all(p["review_status"] == "REVIEW_REQUIRED" for p in doc["proposals"])

    principal_prop = next(p for p in doc["proposals"] if p["term"] == "principal")
    assert principal_prop["normalized"] == "5000000.00"
    assert principal_prop["matches_contract_record"] is True


def test_alembic_0003_adds_ocr_columns(tmp_path: Path) -> None:
    db_path = tmp_path / "alembic_0003_verify.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    eng = create_db_engine(Settings(_env_file=None, app_env="testing", database_url=db_url))
    try:
        assert schema_drift(eng) == []
        insp = inspect(eng)
        cols = {c["name"] for c in insp.get_columns("contract_documents")}
        assert {"extraction_method", "ocr_confidence", "ocr_status", "review_status"} <= cols
    finally:
        eng.dispose()
