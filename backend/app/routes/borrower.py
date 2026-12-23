"""REST API endpoints for Everyday Borrower Mode calculators."""

from fastapi import APIRouter

from app.schemas.borrower import (
    EMIBreakdownRequest,
    EMIBreakdownResponse,
    ForeclosureEstimateRequest,
    ForeclosureEstimateResponse,
    KFSCheckRequest,
    KFSCheckResponse,
)
from app.services.borrower import BorrowerCalculatorService

router = APIRouter(prefix="/borrower", tags=["Everyday Borrower Mode"])


@router.post(
    "/emi-breakdown",
    response_model=EMIBreakdownResponse,
    summary="Break down a monthly bank deduction into principal, interest, and extra variance",
)
def emi_breakdown(payload: EMIBreakdownRequest) -> EMIBreakdownResponse:
    return BorrowerCalculatorService().calculate_emi_breakdown(payload)


@router.post(
    "/kfs-check",
    response_model=KFSCheckResponse,
    summary="Compute net disbursement and RBI KFS all-inclusive APR from offer terms and upfront fees",
)
def kfs_check(payload: KFSCheckRequest) -> KFSCheckResponse:
    return BorrowerCalculatorService().check_kfs_offer(payload)


@router.post(
    "/foreclosure-estimate",
    response_model=ForeclosureEstimateResponse,
    summary="Estimate early payoff amount including broken-period interest and RBI zero-foreclosure-fee check",
)
def foreclosure_estimate(payload: ForeclosureEstimateRequest) -> ForeclosureEstimateResponse:
    return BorrowerCalculatorService().estimate_foreclosure(payload)
