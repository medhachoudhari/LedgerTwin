"""CSV import and loading of benchmark-rate history.

Required columns: benchmark_name, effective_date (YYYY-MM-DD), rate_percent, source_reference.
Optional: notes. The file is accepted or rejected as a whole so a series is never half-loaded.
A row that matches an existing (benchmark, effective date) with the same rate is skipped as a duplicate;
one with a different rate is a conflict and rejects the file (values are never overwritten silently).
"""

import csv
import io
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ContractValidationError
from app.models.benchmark import BenchmarkRateRecord
from app.services.benchmark.domain import BenchmarkHistory, BenchmarkPoint

REQUIRED = ("benchmark_name", "effective_date", "rate_percent", "source_reference")
MAX_BYTES = 1024 * 1024
MAX_ROWS = 5000


@dataclass
class BenchmarkImportResult:
    batch_id: str
    source_filename: str
    total_rows: int
    inserted: int
    duplicates_skipped: int
    errors: list[dict] = field(default_factory=list)


class BenchmarkService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def import_csv(self, content: bytes, filename: str) -> BenchmarkImportResult:
        if len(content) > MAX_BYTES:
            raise ContractValidationError("Benchmark file is too large.", error_code="BENCHMARK_FILE_TOO_LARGE")
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ContractValidationError("File must be UTF-8 text.", error_code="BENCHMARK_FILE_INVALID") from exc
        reader = csv.DictReader(io.StringIO(text))
        header = [h.strip() for h in (reader.fieldnames or [])]
        missing = [c for c in REQUIRED if c not in header]
        if missing:
            raise ContractValidationError(
                f"Missing required column(s): {', '.join(missing)}.",
                error_code="BENCHMARK_FILE_INVALID",
                details={"missing_columns": missing, "required": list(REQUIRED)},
            )
        batch_id = f"BMK-{uuid.uuid4().hex[:12].upper()}"
        errors: list[dict] = []
        parsed: list[tuple[int, BenchmarkPoint, str, str | None]] = []
        seen: dict[tuple[str, date], tuple[int, Decimal]] = {}
        total = 0
        for row_no, raw in enumerate(reader, start=2):
            row = {(k or "").strip(): (v or "").strip() for k, v in raw.items()}
            if not any(row.values()):
                continue
            total += 1
            if total > MAX_ROWS:
                raise ContractValidationError("Too many rows.", error_code="BENCHMARK_FILE_TOO_LARGE")

            def err(code: str, msg: str) -> None:
                errors.append({"row_number": row_no, "error_code": code, "message": msg})

            try:
                eff = date.fromisoformat(row["effective_date"])
            except ValueError:
                err("INVALID_DATE", "effective_date must be YYYY-MM-DD.")
                continue
            try:
                rate = Decimal(row["rate_percent"])
            except InvalidOperation:
                err("INVALID_RATE", "rate_percent must be a decimal number.")
                continue
            try:
                point = BenchmarkPoint(row["benchmark_name"], eff, rate, row["source_reference"])
            except ContractValidationError as exc:
                err(exc.error_code, exc.message)
                continue
            key = (point.benchmark_name, eff)
            if key in seen:
                if seen[key][1] == rate:
                    err("DUPLICATE_IN_FILE", f"Repeats row {seen[key][0]}.")
                else:
                    err("CONFLICT_IN_FILE", f"Different rate for the same date as row {seen[key][0]}.")
                continue
            seen[key] = (row_no, rate)
            parsed.append((row_no, point, row["rate_percent"], row.get("notes") or None))

        inserted = duplicates = 0
        to_add: list[BenchmarkRateRecord] = []
        for row_no, point, text_rate, notes in parsed:
            existing = self.db.scalar(
                select(BenchmarkRateRecord).where(
                    BenchmarkRateRecord.benchmark_name == point.benchmark_name,
                    BenchmarkRateRecord.effective_date == point.effective_date,
                )
            )
            if existing is not None:
                if existing.rate_percent == point.rate_percent:
                    duplicates += 1
                else:
                    errors.append({
                        "row_number": row_no,
                        "error_code": "CONFLICTS_WITH_STORED_RATE",
                        "message": f"Stored rate for this date is {existing.rate_percent}; refusing to overwrite.",
                    })
                continue
            to_add.append(BenchmarkRateRecord(
                benchmark_name=point.benchmark_name, effective_date=point.effective_date,
                rate_percent=point.rate_percent, source_reference=point.source_reference, notes=notes,
                original_rate_text=text_rate, import_batch_id=batch_id, source_filename=filename[:255],
                source_row_number=row_no,
            ))
        hard = [e for e in errors if e["error_code"] != "DUPLICATE_IN_FILE"]
        if hard:
            raise ContractValidationError(
                "Benchmark file rejected; nothing was loaded.",
                error_code="BENCHMARK_FILE_REJECTED",
                details={"errors": errors, "total_rows": total},
            )
        self.db.add_all(to_add)
        self.db.commit()
        inserted = len(to_add)
        return BenchmarkImportResult(batch_id, filename, total, inserted, duplicates + len(errors), errors)

    def list_benchmarks(self) -> list[dict]:
        rows = self.db.execute(select(BenchmarkRateRecord).order_by(
            BenchmarkRateRecord.benchmark_name, BenchmarkRateRecord.effective_date)).scalars().all()
        out: dict[str, dict] = {}
        for r in rows:
            d = out.setdefault(r.benchmark_name, {"benchmark_name": r.benchmark_name, "points": 0,
                                                  "first_effective_date": r.effective_date, "last_effective_date": r.effective_date})
            d["points"] += 1
            d["last_effective_date"] = r.effective_date
        return list(out.values())

    def records(self, name: str) -> list[BenchmarkRateRecord]:
        return list(self.db.execute(select(BenchmarkRateRecord).where(
            BenchmarkRateRecord.benchmark_name == name).order_by(BenchmarkRateRecord.effective_date)).scalars())

    def history(self, name: str) -> BenchmarkHistory:
        recs = self.records(name)
        return BenchmarkHistory(name, [
            BenchmarkPoint(r.benchmark_name, r.effective_date, r.rate_percent, r.source_reference) for r in recs])
