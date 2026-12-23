"""REST endpoints: benchmark history management and the independent floating-rate Shadow Ledger."""

from fastapi import APIRouter, Depends, File, UploadFile, status
from sqlalchemy.orm import Session

from app.core.exceptions import ResourceNotFoundError
from app.database.session import get_db
from app.schemas.floating import (
    BenchmarkHistoryResponse,
    BenchmarkImportResponse,
    BenchmarkListResponse,
    BenchmarkPointResponse,
    FloatingLedgerRequest,
    ledger_to_response,
)
from app.services.benchmark.service import BenchmarkService
from app.services.floating.engine import FloatingRateShadowLedgerEngine

benchmarks_router = APIRouter(prefix="/benchmarks", tags=["Benchmark Rates"])
floating_ledger_router = APIRouter(prefix="/floating-ledger", tags=["Floating-Rate Shadow Ledger"])


@benchmarks_router.post("/import", response_model=BenchmarkImportResponse, status_code=status.HTTP_201_CREATED,
                        summary="Import user-supplied, source-referenced benchmark rate history (CSV)")
async def import_benchmark_csv(file: UploadFile = File(...), db: Session = Depends(get_db)) -> BenchmarkImportResponse:
    result = BenchmarkService(db).import_csv(await file.read(), file.filename or "benchmark.csv")
    return BenchmarkImportResponse(**result.__dict__)


@benchmarks_router.get("", response_model=BenchmarkListResponse, summary="List loaded benchmarks")
def list_benchmarks(db: Session = Depends(get_db)) -> BenchmarkListResponse:
    return BenchmarkListResponse(benchmarks=BenchmarkService(db).list_benchmarks())


@benchmarks_router.get("/{benchmark_name}/history", response_model=BenchmarkHistoryResponse,
                       summary="Effective-dated rate history and change timeline of one benchmark")
def benchmark_history(benchmark_name: str, db: Session = Depends(get_db)) -> BenchmarkHistoryResponse:
    records = BenchmarkService(db).records(benchmark_name)
    if not records:
        raise ResourceNotFoundError(f"No history for benchmark '{benchmark_name}'.", details={"benchmark_name": benchmark_name})
    changes = []
    for prev, cur in zip(records[:-1], records[1:]):
        changes.append({
            "effective_date": cur.effective_date.isoformat(),
            "from_rate_percent": format(prev.rate_percent, "f"),
            "to_rate_percent": format(cur.rate_percent, "f"),
            "change_percent_points": format(cur.rate_percent - prev.rate_percent, "f"),
        })
    return BenchmarkHistoryResponse(
        benchmark_name=benchmark_name,
        total_points=len(records),
        points=[BenchmarkPointResponse(
            effective_date=r.effective_date, rate_percent=format(r.rate_percent, "f"),
            source_reference=r.source_reference, notes=r.notes, import_batch_id=r.import_batch_id,
            source_filename=r.source_filename, source_row_number=r.source_row_number, imported_at=r.imported_at,
        ) for r in records],
        changes=changes,
    )


@floating_ledger_router.post("/calculate", status_code=status.HTTP_200_OK,
                             summary="Reconstruct a floating-rate loan from contract terms and stored benchmark history")
def calculate_floating_ledger(payload: FloatingLedgerRequest, db: Session = Depends(get_db)) -> dict:
    """Stateless and reproducible: reads no lender statement; the response carries a calculation fingerprint."""
    terms = payload.to_terms()
    history = BenchmarkService(db).history(terms.benchmark_name)
    return ledger_to_response(FloatingRateShadowLedgerEngine().build(terms, history))
