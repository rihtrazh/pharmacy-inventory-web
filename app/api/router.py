from fastapi import APIRouter

from app.cash.router import router as cash_router
from app.catalog.router import router as catalog_router
from app.core.errors import ErrorResponse
from app.documents.router import router as documents_router
from app.marking.router import router as marking_router
from app.receipts.router import router as receipts_router
from app.reports.router import router as reports_router
from app.stock.router import router as stock_router
from app.users.router import router as user_router

api_router = APIRouter(prefix="/api/v1", responses={422: {"model": ErrorResponse}})

api_router.include_router(user_router)
api_router.include_router(stock_router)
api_router.include_router(catalog_router)
api_router.include_router(documents_router)
api_router.include_router(receipts_router)

api_router.include_router(marking_router)
api_router.include_router(cash_router)

api_router.include_router(reports_router)
