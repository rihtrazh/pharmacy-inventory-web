from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.users.models import User
from app.users.permissions import Role
from app.users.schemas import EmployeeData, UpdateEmployee


class UserRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def by_id(self, user_id: int) -> User | None:
        return await self.session.get(User, user_id, populate_existing=True)

    async def by_login(self, login: str) -> User | None:
        return await self.session.scalar(select(User).where(User.login == login))

    async def list_users(self, offset: int, limit: int) -> list[User]:
        return list(
            await self.session.scalars(
                select(User).order_by(User.id).offset(offset).limit(limit)
            )
        )

    async def has_manager(self, excluding: int | None = None) -> bool:
        query = select(User.id).where(User.is_active, User.role == Role.MANAGER)
        if excluding is not None:
            query = query.where(User.id != excluding)
        return await self.session.scalar(query.limit(1)) is not None

    async def create(self, data: EmployeeData, password_hash: str) -> User:
        user = User(
            login=data.login,
            name=data.name,
            role=data.role,
            password_hash=password_hash,
            is_active=True,
        )
        self.session.add(user)
        await self.session.flush()
        return user

    async def update(
        self, user: User, data: UpdateEmployee, password_hash: str | None
    ) -> None:
        user.login, user.name, user.role = data.login, data.name, data.role
        user.is_active = data.is_active
        if password_hash is not None:
            user.password_hash = password_hash
        await self.session.flush()
