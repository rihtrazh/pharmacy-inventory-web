from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.core.schemas import Command, ShortText
from app.users.permissions import Permission, Role

type Password = Annotated[SecretStr, Field(min_length=1, max_length=256)]


class Login(Command):
    login: ShortText
    password: Password


class EmployeeData(Command):
    login: ShortText
    name: ShortText
    role: Role


class CreateEmployee(EmployeeData):
    password: Password


class UpdateEmployee(EmployeeData):
    is_active: bool
    password: Password | None = None


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    login: str
    name: str
    role: Role
    is_active: bool


class Profile(UserRead):
    permissions: list[Permission]
