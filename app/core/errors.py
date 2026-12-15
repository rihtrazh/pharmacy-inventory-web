from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class ErrorResponse(BaseModel):
    code: str
    message: str
    field: str | None = None


class AppError(Exception):
    def __init__(self, code: str, message: str, field: str | None = None):
        super().__init__(message)
        self.code = code
        self.field = field


_STATUS = {
    "invalid_invoice": 422,
    "wrong_recipient": 422,
    "unknown_supplier": 422,
    "xml_content_type": 415,
    "invoice_too_large": 413,
    "catalog_not_found": 404,
    "duplicate_gtin": 409,
    "code_conflict": 409,
    "invoice_conflict": 409,
    "document_not_found": 404,
    "document_state": 409,
    "stale_revision": 409,
    "series_conflict": 409,
    "invalid_allocation": 422,
    "product_required": 422,
    "incomplete_checks": 422,
    "receipt_discrepancy": 422,
    "invalid_scans": 422,
    "expiry_check_not_found": 404,
    "expiry_action_conflict": 409,
    "invalid_period": 422,
    "catalog_identity": 409,
    "stock_operation": 409,
    "cash_event_not_found": 404,
    "cash_conflict": 409,
    "evotor_auth_required": 401,
    "mdlp_auth_required": 401,
    "mdlp_conflict": 409,
    "pack_in_stock": 409,
    "mdlp_codes_mismatch": 409,
    "mdlp_notification_required": 409,
    "login_required": 401,
    "invalid_credentials": 401,
    "forbidden": 403,
    "invalid_origin": 403,
    "user_not_found": 404,
    "login_taken": 409,
    "last_manager": 409,
    "already_initialized": 409,
    "password_required": 422,
}


async def app_error_response(request: Request, exc: AppError) -> JSONResponse:
    body = {"code": exc.code, "message": str(exc)}
    if exc.field:
        body["field"] = exc.field
    return JSONResponse(body, status_code=_STATUS[exc.code])


async def validation_error_response(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # Pydantic's full error includes the input, which can contain a password.
    error = exc.errors()[0]
    field = ".".join(str(item) for item in error["loc"][1:])
    body = {"code": "invalid_input", "message": error["msg"]}
    if field:
        body["field"] = field
    return JSONResponse(body, status_code=422)
