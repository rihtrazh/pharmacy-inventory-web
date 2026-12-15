import tomllib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.api.router import api_router
from app.core.config import PROJECT_ROOT, settings
from app.core.errors import AppError, app_error_response, validation_error_response
from app.db.session import engine


# выполнение кода при запуске и завершении приложения
@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    try:
        yield
    finally:
        # закрываем все соединения из пула и заменяем сам пул на новый и пустой
        await engine.dispose()


with (PROJECT_ROOT / "pyproject.toml").open("rb") as metadata:
    version = tomllib.load(metadata)["project"]["version"]

app = FastAPI(
    title=settings.app_name,
    version=version,
    debug=settings.debug,
    lifespan=lifespan,
)  # создаем ASGI-приложение

# подключаем центральный маршрутизатор со всеми эндпоинтами
app.add_exception_handler(AppError, app_error_response)
app.add_exception_handler(RequestValidationError, validation_error_response)
app.include_router(api_router)
