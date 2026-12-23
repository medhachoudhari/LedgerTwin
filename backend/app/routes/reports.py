"""REST API endpoints for MCA Rule 11(g) tamper-evident Evidence Pack exports."""

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.models.auth import UserRecord
from app.routes.deps import get_optional_user
from app.services.audit.evidence_pack import EvidencePackService

router = APIRouter(prefix="/reports", tags=["MCA Rule 11(g) Reports"])


@router.post(
    "/{loan_id}/evidence-pack",
    summary="Export an MCA Rule 11(g) tamper-evident Evidence Pack ZIP for a loan",
    responses={200: {"content": {"application/zip": {}}}},
)
def export_evidence_pack(
    loan_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: UserRecord | None = Depends(get_optional_user),
) -> Response:
    actor = user.email if user else "system"
    pack = EvidencePackService(db, app_version=settings.app_version).build_evidence_pack(
        loan_id, actor_id=actor
    )
    safe_name = pack.loan_id.replace('"', "").replace("/", "_")
    return Response(
        content=pack.zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}_evidence_pack.zip"'
        },
    )
