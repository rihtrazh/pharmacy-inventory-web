from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from app.db.session import SessionDep
from app.users import service
from app.users.schemas import CreateEmployee, Login, Profile, UpdateEmployee, UserRead
from app.users.security import ActorId, check_origin, clear_session, set_session

router = APIRouter(tags=["Сотрудники"])


@router.post("/auth/login", dependencies=[Depends(check_origin)])
async def login(data: Login, session: SessionDep, response: Response) -> Profile:
    profile = await service.login(session, data)
    set_session(response, profile.id)
    return profile


@router.get("/auth/me")
async def me(session: SessionDep, actor: ActorId) -> Profile:
    return await service.my_profile(session, actor)


@router.post("/auth/logout", status_code=204, dependencies=[Depends(check_origin)])
async def logout(response: Response) -> None:
    clear_session(response)


@router.get("/users")
async def get_users(
    session: SessionDep,
    actor: ActorId,
    offset: Annotated[int, Query(ge=0, le=2147483647)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[UserRead]:
    return await service.list_users(session, actor, offset, limit)


@router.post("/users", status_code=201)
async def create_user(
    data: CreateEmployee, session: SessionDep, actor: ActorId
) -> UserRead:
    return await service.create_user(session, actor, data)


@router.put("/users/{user_id}")
async def update_user(
    user_id: Annotated[int, Path(ge=1, le=2147483647)],
    data: UpdateEmployee,
    session: SessionDep,
    actor: ActorId,
) -> UserRead:
    return await service.update_user(session, actor, user_id, data)
