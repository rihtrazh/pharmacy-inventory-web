from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, Header, Request, Response
from fastapi.security import APIKeyCookie
from itsdangerous import BadData, URLSafeTimedSerializer
from pydantic import SecretStr
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.errors import AppError

COOKIE = "pharmacy_session"
_hasher = PasswordHasher()
_signer = URLSafeTimedSerializer(
    settings.session_secret.get_secret_value(), salt="employee-session"
)
# Verify the same type of hash for unknown logins and accounts without credentials.
_dummy_hash = _hasher.hash("unused")


async def hash_password(password: SecretStr) -> str:
    return await run_in_threadpool(_hasher.hash, password.get_secret_value())


async def password_matches(stored_hash: str | None, password: SecretStr) -> bool:
    try:
        return await run_in_threadpool(
            _hasher.verify, stored_hash or _dummy_hash, password.get_secret_value()
        )
    except VerifyMismatchError:
        return False


type CsrfHeader = Annotated[
    str | None,
    Header(
        alias="X-CSRF-Protection", description="Для изменяющей команды передайте 1."
    ),
]


def check_origin(request: Request, csrf: CsrfHeader = None) -> None:
    origin = str(settings.app_origin).rstrip("/")
    if request.headers.get("origin") != origin or csrf != "1":
        raise AppError(
            "invalid_origin",
            "Для команды требуется запрос из приложения аптечного пункта.",
        )


def session_user_id(
    request: Request,
    token: Annotated[str | None, Depends(APIKeyCookie(name=COOKIE, auto_error=False))],
    csrf: CsrfHeader = None,
) -> int:
    try:
        user_id = _signer.loads(token or "", max_age=settings.session_ttl_seconds)
    except BadData:
        raise AppError("login_required", "Войдите в систему.") from None
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        check_origin(request, csrf)
    return user_id


def set_session(response: Response, user_id: int) -> None:
    response.set_cookie(
        COOKIE,
        _signer.dumps(user_id),
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.app_origin.scheme == "https",
        samesite="strict",
    )


def clear_session(response: Response) -> None:
    response.delete_cookie(
        COOKIE,
        httponly=True,
        secure=settings.app_origin.scheme == "https",
        samesite="strict",
    )


type ActorId = Annotated[int, Depends(session_user_id)]
