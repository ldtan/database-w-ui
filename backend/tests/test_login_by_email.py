"""Signing in with an email instead of a username.

One field takes either; an `@` is what tells them apart. Accepting a second name for
every account is only safe with three things around it, and each has a test here:

- **No username may look like an email**, or one account could take another's
  address as its username and send that person's email sign-in to the wrong account.
- **An address is unique regardless of case**, because it is looked up that way.
- **"No such account" answers exactly like "wrong password"** — same status, same
  message, and the same argon2 check — so the login form cannot be used to learn
  whether an address has an account here.

The throttle's half (both names share one budget) is in test_login_throttle.py.
"""
from contextlib import asynccontextmanager

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from main import create_app
from src.auth.dependencies import get_current_user
from src.auth.helpers import decode_access_token, get_password_hash
from src.auth.tokens import services as token_services
from src.auth.users.batch.parsing import parse_file
from src.auth.users.batch.services import import_users
from src.auth.users.models import User
from src.auth.users.schemas import UserCreate
from src.auth.users.services import UserService
from src.infrastructure import database as db_module

INCORRECT = "Incorrect username, email or password"


async def _make_user(
    session_factory,
    name: str,
    password: str = "rightpw123",
    email: str | None = None,
    **extra,
):
    async with session_factory() as db:
        return await UserService.create(
            db,
            UserCreate(
                username=name,
                email=email or f"{name}@example.com",
                password=password,
                **extra,
            ),
        )


async def _admin(session_factory):
    async with session_factory() as db:
        user = await UserService.create(
            db,
            UserCreate(username="root", email="root@example.com", password="pw12345"),
        )
        user.is_superuser = True
        await db.commit()
        return user


async def _login(client, name: str, password: str):
    return await client.post(
        "/api/auth/tokens/login", data={"username": name, "password": password}
    )


@pytest_asyncio.fixture
def make_client(engine, session_factory):
    @asynccontextmanager
    async def _make(user):
        orig_engine, orig_factory = db_module.engine, db_module.SessionLocal
        db_module.engine = engine
        db_module.SessionLocal = session_factory
        app = create_app()

        async def _current_user():
            return user

        app.dependency_overrides[get_current_user] = _current_user
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
                headers={"Authorization": "Bearer test"},
            ) as client:
                yield client
        finally:
            db_module.engine, db_module.SessionLocal = orig_engine, orig_factory

    return _make


# --- signing in --------------------------------------------------------------------


async def test_an_email_signs_in_as_its_account(client, session_factory):
    user = await _make_user(session_factory, "ada")

    resp = await _login(client, "ada@example.com", "rightpw123")

    assert resp.status_code == 200, resp.text
    claims = decode_access_token(resp.json()["access_token"])
    # The token names the account by its username whichever name was typed: the
    # rest of the app reads that claim, and knows nothing about emails in it.
    assert claims.username == "ada"
    assert claims.user_uuid == str(user.uuid)


async def test_an_email_is_matched_in_any_case_and_trimmed(client, session_factory):
    # EmailStr keeps the local part's case, so this is stored as typed here.
    await _make_user(session_factory, "jo", email="Jo.Doe@example.com")

    for typed in ("jo.doe@example.com", "JO.DOE@EXAMPLE.COM", "  Jo.Doe@example.com "):
        resp = await _login(client, typed, "rightpw123")
        assert resp.status_code == 200, (typed, resp.text)


async def test_the_username_still_signs_in_and_stays_exact(client, session_factory):
    await _make_user(session_factory, "grace")

    assert (await _login(client, "grace", "rightpw123")).status_code == 200
    # Unchanged behaviour: only the email lookup folds case.
    assert (await _login(client, "Grace", "rightpw123")).status_code == 401


async def test_every_refusal_reads_the_same(client, session_factory):
    """Which half was wrong is the one thing the reply must not say."""
    await _make_user(session_factory, "lin")

    attempts = [
        ("lin@example.com", "wrong"),       # real address, wrong password
        ("lin", "wrong"),                   # real username, wrong password
        ("nobody@example.com", "wrong"),    # no such address
        ("nobody", "wrong"),                # no such username
    ]
    for name, password in attempts:
        resp = await _login(client, name, password)
        assert resp.status_code == 401, (name, resp.text)
        assert resp.json()["detail"] == INCORRECT, name


async def test_an_unknown_account_still_costs_a_password_check(
    client, session_factory, monkeypatch
):
    """Otherwise "no such account" answers an argon2 check faster than "wrong
    password", and the difference says whether an address is registered here."""
    calls = []
    real = token_services.verify_password_async

    async def counting(plain, hashed):
        calls.append(hashed)
        return await real(plain, hashed)

    monkeypatch.setattr(token_services, "verify_password_async", counting)

    resp = await _login(client, "nobody@example.com", "whatever")

    assert resp.status_code == 401
    assert len(calls) == 1
    # Against a real argon2 hash, so it costs what a real check costs.
    assert calls[0].startswith("$argon2")


async def test_a_deleted_accounts_email_does_not_sign_in(client, session_factory):
    user = await _make_user(session_factory, "gone")
    async with session_factory() as db:
        assert await UserService.delete(db, user.uuid)

    resp = await _login(client, "gone@example.com", "rightpw123")
    assert resp.status_code == 401
    assert resp.json()["detail"] == INCORRECT


async def test_a_deactivated_accounts_email_is_refused_as_inactive(
    client, session_factory
):
    await _make_user(session_factory, "paused", is_active=False)

    resp = await _login(client, "paused@example.com", "rightpw123")
    assert resp.status_code == 403


# --- a username is never an email -------------------------------------------------


async def test_creating_a_username_with_an_at_sign_is_refused(
    session_factory, make_client
):
    admin = await _admin(session_factory)
    async with make_client(admin) as client:
        resp = await client.post(
            "/api/auth/users/",
            json={
                "username": "victim@example.com",
                "email": "squatter@example.com",
                "password": "pw12345",
            },
        )
    assert resp.status_code == 422, resp.text
    assert "can't contain @" in resp.text


async def test_renaming_to_an_at_sign_is_refused(session_factory, make_client):
    """Anyone may rename their own account, so this is the route an ordinary user
    would take to squat on someone else's address."""
    user = await _make_user(session_factory, "renamer")
    async with make_client(user) as client:
        resp = await client.patch(
            f"/api/auth/users/{user.uuid}", json={"username": "victim@example.com"}
        )
    assert resp.status_code == 422, resp.text
    async with session_factory() as db:
        assert (await UserService.get_by_uuid(db, user.uuid)).username == "renamer"


async def test_a_batch_row_with_an_at_sign_username_is_a_row_error(
    session_factory, user_id
):
    parsed = parse_file(
        "username,email\nfine,fine@example.com\nbad@example.com,bad@example.com\n"
    )
    async with session_factory() as db:
        summary = await import_users(db, parsed)

    assert [c.username for c in summary.created] == ["fine"]
    assert len(summary.errors) == 1
    assert summary.errors[0].row == 3
    assert "can't contain @" in summary.errors[0].message


async def test_an_older_at_sign_username_keeps_working(session_factory, make_client):
    """Accounts named before the rule are left as they are: they still sign in by
    that name, and saving anything else about them does not trip over it."""
    async with session_factory() as db:
        legacy = User(
            username="old@style",
            email="legacy@example.com",
            password=get_password_hash("rightpw123"),
            is_active=True,
        )
        db.add(legacy)
        await db.commit()
        legacy = await UserService.get_by_username(db, "old@style")

    async with make_client(legacy) as client:
        # No account has the address "old@style", so the username fallback finds it.
        resp = await _login(client, "old@style", "rightpw123")
        assert resp.status_code == 200, resp.text
        assert (await _login(client, "legacy@example.com", "rightpw123")).status_code == 200

        # What the People dialog sends: every field, the username unchanged.
        resp = await client.patch(
            f"/api/auth/users/{legacy.uuid}",
            json={"username": "old@style", "email": "legacy2@example.com"},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["email"] == "legacy2@example.com"


# --- an address is unique regardless of case --------------------------------------


async def test_an_email_differing_only_by_case_is_taken(session_factory, make_client):
    await _make_user(session_factory, "first", email="dup@example.com")
    other = await _make_user(session_factory, "other")
    admin = await _admin(session_factory)

    async with make_client(admin) as client:
        created = await client.post(
            "/api/auth/users/",
            json={"username": "second", "email": "DUP@example.com", "password": "pw12345"},
        )
        assert created.status_code == 409, created.text

        updated = await client.patch(
            f"/api/auth/users/{other.uuid}", json={"email": "Dup@Example.com"}
        )
        assert updated.status_code == 409, updated.text


async def test_a_batch_row_with_a_case_variant_email_is_a_row_error(
    session_factory, user_id
):
    await _make_user(session_factory, "first", email="dup@example.com")

    async with session_factory() as db:
        summary = await import_users(db, parse_file("username,email\nsecond,DUP@example.com\n"))

    assert summary.created == []
    assert len(summary.errors) == 1
    assert summary.errors[0].row == 2
    async with session_factory() as db:
        assert await UserService.get_by_username(db, "second") is None
