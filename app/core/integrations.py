from secrets import compare_digest

from pydantic import SecretStr

from app.core.errors import AppError


def verify_key(key: str | None, secret: SecretStr | None, missing_code: str):
    if key is None:
        raise AppError(missing_code, "Требуется ключ имитатора.")
    if not secret or not compare_digest(
        key.encode(), secret.get_secret_value().encode()
    ):
        raise AppError("forbidden", "Недостаточно прав для входа имитатора.")
