import asyncio

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.errors import AppError
from app.users.models import User
from app.users.schemas import CreateEmployee, Login, UpdateEmployee
from app.users.service import bootstrap_manager, create_user, update_user


async def test_upgrade_preserves_staff(schema_engine, upgrade):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "71d941812b6e")
        await conn.execute(
            text("INSERT INTO users (id, name) VALUES (10, 'Анна'), (12, 'Анна')")
        )
        await conn.run_sync(upgrade, "head")
        rows = (
            await conn.execute(
                text(
                    "SELECT id,name,login,role,is_active,password_hash FROM users ORDER BY id"
                )
            )
        ).all()
        assert rows == [
            (10, "Анна", "legacy-10", "pharmacist", False, None),
            (12, "Анна", "legacy-12", "pharmacist", False, None),
        ]
        assert (
            await conn.execute(
                text("SELECT id,expiry_warning_days FROM warehouse_settings")
            )
        ).one() == (1, 30)
    for sql in [
        "UPDATE users SET is_active=true WHERE id=10",
        "UPDATE users SET role='admin' WHERE id=10",
        "UPDATE users SET login='legacy-12' WHERE id=10",
        "UPDATE warehouse_settings SET expiry_warning_days=-1",
        "INSERT INTO warehouse_settings(id,expiry_warning_days) VALUES (2,1)",
    ]:
        with pytest.raises(IntegrityError):
            async with schema_engine.begin() as conn:
                await conn.execute(text(sql))


async def test_two_managers_cannot_both_deactivate(schema_engine, upgrade):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "head")
    sessions = async_sessionmaker(schema_engine, expire_on_commit=False)
    async with sessions() as session:
        first = await bootstrap_manager(
            session, Login(login="first", password="test"), "Один"
        )
        second = await create_user(
            session,
            first.id,
            CreateEmployee(login="second", name="Два", role="manager", password="test"),
        )
    start = asyncio.Barrier(2)

    async def disable_self(user):
        async with sessions() as session:
            await start.wait()
            data = UpdateEmployee(
                login=user.login, name=user.name, role=user.role, is_active=False
            )
            try:
                await update_user(session, user.id, user.id, data)
            except AppError as exc:
                return exc.code
            return "disabled"

    async with asyncio.timeout(10):
        results = await asyncio.gather(disable_self(first), disable_self(second))
    assert sorted(results) == ["disabled", "last_manager"]
    async with sessions() as session:
        assert (
            len((await session.scalars(select(User.id).where(User.is_active))).all())
            == 1
        )


async def test_local_start_asks_for_password_only_once(
    schema_engine, upgrade, monkeypatch
):
    from app.users import bootstrap

    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "head")
    sessions = async_sessionmaker(schema_engine, expire_on_commit=False)
    monkeypatch.setattr(bootstrap, "session_factory", sessions)
    monkeypatch.setattr(bootstrap, "engine", schema_engine)
    monkeypatch.setattr("sys.argv", ["bootstrap", "--if-empty", "manager"])
    passwords = iter(["test-password"])
    monkeypatch.setattr(bootstrap, "getpass", lambda _: next(passwords))
    await bootstrap.main()
    await bootstrap.main()
    async with sessions() as session:
        manager = (await session.scalars(select(User))).one()
        assert manager.login == "manager" and manager.role == "manager"
