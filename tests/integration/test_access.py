import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.users.models import User
from app.users.schemas import Login
from app.users.security import COOKIE
from app.users.service import bootstrap_manager

API = "/api/v1"
MANAGER = {"login": "manager", "password": "test-key"}
PHARMACIST = {
    "name": "Анна",
    "role": "pharmacist",
    "login": "pharm",
    "password": "test-key",
}


async def sign_in(client, credentials):
    return await client.post(f"{API}/auth/login", json=credentials)


async def test_profile_and_logout(client, manager, test_session_factory):
    assert (await client.get(f"{API}/users")).status_code == 401
    assert (await client.get(f"{API}/auth/me")).status_code == 401
    for login in ("manager", "unknown"):
        response = await sign_in(client, {"login": login, "password": "wrong"})
        assert response.status_code == 401
        assert response.json()["code"] == "invalid_credentials"
    response = await sign_in(client, MANAGER)
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Max-Age=" in cookie
    assert (await client.get(f"{API}/auth/me")).json() == response.json()
    assert set(response.json()["permissions"]) == {
        "view_warehouse",
        "replenishment",
        "manage_users",
        "manage_settings",
        "manage_catalog",
        "accounting_export",
    }
    assert set(response.json()) == {
        "id",
        "name",
        "login",
        "role",
        "is_active",
        "permissions",
    }
    assert (await client.get(f"{API}/users")).json() == [
        manager.model_dump(mode="json")
    ]
    async with test_session_factory() as session:
        assert (
            await session.scalar(
                select(User.password_hash).where(User.id == manager.id)
            )
        ).startswith("$argon2id$")
        with pytest.raises(AppError, match="уже существует"):
            async with test_session_factory() as other:
                await bootstrap_manager(other, Login(**MANAGER), "Еще один")
    assert (await client.post(f"{API}/auth/logout")).status_code == 204
    assert (await client.get(f"{API}/auth/me")).status_code == 401


async def test_employee_lifecycle(client, manager):
    await sign_in(client, MANAGER)
    manager_cookie = client.cookies.get(COOKIE)
    created = await client.post(f"{API}/users", json=PHARMACIST)
    assert created.status_code == 201
    user = created.json()
    assert set(user) == {"id", "login", "name", "role", "is_active"}
    assert (await client.post(f"{API}/users", json=PHARMACIST)).status_code == 409
    credentials = {"login": "pharm", "password": "test-key"}
    response = await sign_in(client, credentials)
    assert response.status_code == 200
    assert set(response.json()["permissions"]) == {
        "view_warehouse",
        "replenishment",
        "map_product_code",
        "operate_stock",
        "retry_check",
    }
    pharm_cookie = client.cookies.get(COOKIE)
    employee_url = f"{API}/users/{user['id']}"
    data = {k: v for k, v in user.items() if k != "id"}
    for method, path, body in [
        ("GET", "/users", None),
        ("POST", "/users", PHARMACIST),
        ("PUT", employee_url[len(API) :], data),
        ("GET", "/settings", None),
        ("PUT", "/settings", {"expiry_warning_days": 0, "mdlp_recipient_id": None}),
    ]:
        assert (await client.request(method, API + path, json=body)).status_code == 403
    client.cookies.clear()
    client.cookies.set(COOKIE, manager_cookie)
    data["role"] = "manager"
    assert (await client.put(employee_url, json=data)).status_code == 200
    client.cookies.clear()
    client.cookies.set(COOKIE, pharm_cookie)
    assert (await client.get(f"{API}/users")).status_code == 200
    data["is_active"] = False
    assert (await client.put(employee_url, json=data)).status_code == 200
    assert (await client.get(f"{API}/auth/me")).status_code == 401
    assert (await sign_in(client, credentials)).status_code == 401


async def test_last_manager_and_validation(client, manager):
    await sign_in(client, MANAGER)
    path = f"{API}/users/{manager.id}"
    data = manager.model_dump(exclude={"id"})
    for changes in ({"role": "pharmacist"}, {"is_active": False}):
        response = await client.put(path, json=data | changes)
        assert response.status_code == 409
        assert response.json()["code"] == "last_manager"
    assert (await client.get(f"{API}/users")).json() == [
        manager.model_dump(mode="json")
    ]
    assert (await client.put(f"{API}/users/2147483647", json=data)).status_code == 404
    response = await client.post(
        f"{API}/users", json=PHARMACIST | {"password_hash": "sensitive"}
    )
    assert response.status_code == 422
    assert (
        "sensitive" not in response.text and PHARMACIST["password"] not in response.text
    )
    for days in (-1, 2**31, 1.5):
        assert (
            await client.put(
                f"{API}/settings",
                json={"expiry_warning_days": days, "mdlp_recipient_id": None},
            )
        ).status_code == 422
    point = {"expiry_warning_days": 0, "mdlp_recipient_id": "00001"}
    assert (await client.put(f"{API}/settings", json=point)).json() == point
    assert (await client.get(f"{API}/settings")).json() == point


async def test_csrf_and_invalid_session(client, manager, monkeypatch):
    from app.core.config import settings

    for headers in (
        {"Origin": "https://foreign.example"},
        {"Origin": ""},
        {"X-CSRF-Protection": ""},
    ):
        response = await client.post(f"{API}/auth/login", json=MANAGER, headers=headers)
        assert response.status_code == 403
        assert COOKIE not in client.cookies
    await sign_in(client, MANAGER)
    response = await client.post(
        f"{API}/users", json=PHARMACIST, headers={"Origin": "null"}
    )
    assert response.status_code == 403
    assert len((await client.get(f"{API}/users")).json()) == 1
    # Token expiry is checked by the server, independently of browser cookie retention.
    from itsdangerous import TimestampSigner

    issued_at = TimestampSigner(b"test").get_timestamp()
    monkeypatch.setattr(
        TimestampSigner,
        "get_timestamp",
        lambda self: issued_at + settings.session_ttl_seconds + 1,
    )
    assert (await client.get(f"{API}/auth/me")).status_code == 401
    client.cookies.clear()
    client.cookies.set(COOKIE, "invalid")
    assert (await client.get(f"{API}/auth/me")).status_code == 401


async def test_reactivate_migrated_account(client, manager, test_session_factory):
    async with test_session_factory.begin() as session:
        legacy = User(
            name="Сотрудник", login="legacy-100", role="pharmacist", is_active=False
        )
        session.add(legacy)
        await session.flush()
        user_id = legacy.id
    await sign_in(client, MANAGER)
    payload = {
        "name": "Сотрудник",
        "login": "staff",
        "role": "pharmacist",
        "is_active": True,
    }
    response = await client.put(f"{API}/users/{user_id}", json=payload)
    assert (
        response.status_code == 422 and response.json()["code"] == "password_required"
    )
    response = await client.put(
        f"{API}/users/{user_id}", json=payload | {"password": "new-key"}
    )
    assert response.json()["id"] == user_id
    assert (
        await sign_in(client, {"login": "staff", "password": "new-key"})
    ).status_code == 200


def test_openapi_access_contract():
    from app.main import app

    paths = app.openapi()["paths"]
    assert paths[f"{API}/users"]["get"]["security"]
    assert paths[f"{API}/users"]["post"]["responses"]["422"]["content"][
        "application/json"
    ]["schema"]["$ref"].endswith("/ErrorResponse")
    assert "201" in paths[f"{API}/users"]["post"]["responses"]
    assert "204" in paths[f"{API}/auth/logout"]["post"]["responses"]
    assert {"get", "put"} == set(paths[f"{API}/settings"])


async def test_user_edit_conflict_and_pagination(client, manager):
    await sign_in(client, MANAGER)
    user = (await client.post(f"{API}/users", json=PHARMACIST)).json()
    path = f"{API}/users/{user['id']}"
    data = {k: v for k, v in user.items() if k != "id"}
    response = await client.put(
        path, json=data | {"name": "Новое имя", "login": manager.login}
    )
    assert response.status_code == 409 and response.json()["field"] == "login"
    assert (await client.get(f"{API}/users?limit=1&offset=1")).json() == [user]
    for path in ("/users?limit=101", "/users?offset=-1"):
        assert (await client.get(API + path)).status_code == 422
    assert (await client.put(f"{API}/users/{2**31}", json=data)).status_code == 422
    response = await client.post(f"{API}/users", json=PHARMACIST | {"login": "a\x00b"})
    assert response.status_code == 422


async def test_failed_edit_rolls_back_after_flush(client, manager, monkeypatch):
    from app.users.repository import UserRepository

    await sign_in(client, MANAGER)
    original_update = UserRepository.update

    async def fail_after_flush(*args):
        await original_update(*args)
        raise RuntimeError("Искусственное прерывание после записи")

    monkeypatch.setattr(UserRepository, "update", fail_after_flush)
    with pytest.raises(RuntimeError, match="после записи"):
        await client.put(
            f"{API}/users/{manager.id}",
            json=manager.model_dump(exclude={"id"}) | {"name": "Другое имя"},
        )
    assert (await client.get(f"{API}/users")).json() == [
        manager.model_dump(mode="json")
    ]
