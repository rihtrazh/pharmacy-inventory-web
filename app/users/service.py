from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.transactions import Repositories, transaction
from app.users.models import User
from app.users.permissions import PERMISSIONS, Permission, Role
from app.users.repository import UserRepository
from app.users.schemas import CreateEmployee, Login, Profile, UpdateEmployee, UserRead
from app.users.security import hash_password, password_matches


def profile(user: User) -> Profile:
    return Profile(
        **UserRead.model_validate(user).model_dump(),
        permissions=sorted(PERMISSIONS[user.role]),
    )


async def current_user(users: UserRepository, actor_id: int) -> User:
    actor = await users.by_id(actor_id)
    if not actor or not actor.is_active:
        raise AppError("login_required", "Учетная запись недоступна.")
    return actor


@asynccontextmanager
async def authorized(
    session: AsyncSession,
    actor_id: int,
    permission: Permission,
    *,
    snapshot: bool = False,
    lock_point: bool = False,
    lock_document_id: int | None = None,
) -> AsyncIterator[Repositories]:
    async with transaction(session, snapshot=snapshot) as repos:
        if lock_point:
            # Read the actor only after waiting for any concurrent change of role.
            await repos.stock.settings(lock=True)
        if lock_document_id is not None:
            await repos.documents.lock_header(lock_document_id)
        actor = await current_user(repos.users, actor_id)
        if permission not in PERMISSIONS[actor.role]:
            raise AppError("forbidden", "Недостаточно прав для этой операции.")
        yield repos


async def login(session: AsyncSession, data: Login) -> Profile:
    async with transaction(session) as repos:
        user = await repos.users.by_login(data.login)
        valid = await password_matches(
            user.password_hash if user else None, data.password
        )
        if not valid or not user or not user.is_active:
            raise AppError("invalid_credentials", "Неверный логин или пароль.")
        return profile(user)


async def my_profile(session: AsyncSession, actor_id: int) -> Profile:
    async with transaction(session) as repos:
        return profile(await current_user(repos.users, actor_id))


async def list_users(
    session: AsyncSession, actor_id: int, offset: int, limit: int
) -> list[UserRead]:
    async with authorized(session, actor_id, Permission.MANAGE_USERS) as repos:
        return [
            UserRead.model_validate(user)
            for user in await repos.users.list_users(offset, limit)
        ]


async def check_login(
    users: UserRepository, login: str, owner_id: int | None = None
) -> None:
    owner = await users.by_login(login)
    if owner and owner.id != owner_id:
        raise AppError("login_taken", "Логин уже занят.", "login")


async def add_employee(users: UserRepository, data: CreateEmployee) -> UserRead:
    await check_login(users, data.login)
    user = await users.create(data, await hash_password(data.password))
    return UserRead.model_validate(user)


async def bootstrap_manager(session: AsyncSession, data: Login, name: str) -> UserRead:
    employee = CreateEmployee(**data.model_dump(), name=name, role=Role.MANAGER)
    async with transaction(session) as repos:
        await repos.stock.settings(lock=True)
        if await repos.users.has_manager():
            raise AppError(
                "already_initialized", "Активный руководитель уже существует."
            )
        return await add_employee(repos.users, employee)


async def create_user(
    session: AsyncSession, actor_id: int, data: CreateEmployee
) -> UserRead:
    async with authorized(
        session, actor_id, Permission.MANAGE_USERS, lock_point=True
    ) as repos:
        return await add_employee(repos.users, data)


async def update_user(
    session: AsyncSession, actor_id: int, user_id: int, data: UpdateEmployee
) -> UserRead:
    async with authorized(
        session, actor_id, Permission.MANAGE_USERS, lock_point=True
    ) as repos:
        user = await repos.users.by_id(user_id)
        if not user:
            raise AppError("user_not_found", "Сотрудник не найден.")
        await check_login(repos.users, data.login, user_id)
        if (
            user.role == Role.MANAGER
            and user.is_active
            and (data.role != Role.MANAGER or not data.is_active)
            and not await repos.users.has_manager(excluding=user_id)
        ):
            raise AppError(
                "last_manager", "В пункте должен остаться активный руководитель."
            )
        if data.is_active and not user.password_hash and data.password is None:
            raise AppError(
                "password_required", "Для активации задайте пароль.", "password"
            )
        encoded = (
            await hash_password(data.password) if data.password is not None else None
        )
        await repos.users.update(user, data, encoded)
        return UserRead.model_validate(user)
