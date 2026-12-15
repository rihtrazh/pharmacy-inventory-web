"""Create the first manager: python -m app.users.bootstrap LOGIN 'Имя'."""

import argparse
import asyncio
from getpass import getpass

from pydantic import ValidationError

from app.core.errors import AppError
from app.db.session import engine, session_factory
from app.users.repository import UserRepository
from app.users.schemas import Login
from app.users.service import bootstrap_manager


async def main() -> None:
    parser = argparse.ArgumentParser(description="Создать первого руководителя пункта")
    parser.add_argument("login")
    parser.add_argument("name", nargs="?", default="Руководитель")
    parser.add_argument("--if-empty", action="store_true")
    args = parser.parse_args()
    try:
        if args.if_empty:
            async with session_factory() as session:
                if await UserRepository(session).has_manager():
                    return
        data = Login(login=args.login, password=getpass("Пароль: "))
        async with session_factory() as session:
            user = await bootstrap_manager(session, data, args.name)
        print(f"Создан руководитель {user.login} (ID {user.id}).")
    except AppError as exc:
        parser.exit(1, f"{exc}\n")
    except ValidationError:
        parser.exit(1, "Проверьте длину логина, имени и пароля.\n")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
