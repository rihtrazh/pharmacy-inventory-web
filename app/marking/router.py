from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.security import APIKeyHeader

from app.core.config import settings
from app.core.integrations import verify_key
from app.db.session import SessionDep
from app.marking.exchange import apply_answer
from app.marking.schemas import (
    Exchange,
    Notification,
    NotificationResult,
    ReceiptAnswer,
)
from app.marking.service import receive


def require_mdlp_key(
    key: Annotated[
        str | None, Depends(APIKeyHeader(name="X-MDLP-Key", auto_error=False))
    ],
) -> None:
    verify_key(key, settings.mdlp_api_key, "mdlp_auth_required")


router = APIRouter(
    prefix="/integrations/mdlp", tags=["МДЛП"], dependencies=[Depends(require_mdlp_key)]
)


@router.post("/notifications")
async def notification(data: Notification, session: SessionDep) -> NotificationResult:
    return await receive(session, data)


@router.post("/receipts")
async def receipt(data: ReceiptAnswer, session: SessionDep) -> Exchange:
    return await apply_answer(session, data)
