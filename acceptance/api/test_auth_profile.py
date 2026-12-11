import pytest

from acceptance.app import PASSWORD, set_csrf
from acceptance.scenarios import account, image, json_result

pytestmark = pytest.mark.api


@pytest.mark.fs("F_Auth_3", "F_Auth_6")
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("username", None),
        ("username", "aa"),
        ("username", "x" * 31),
        ("username", "имя"),
        ("username", "-user"),
        ("username", "user-"),
        ("username", "a__b"),
        ("username", "a b"),
        ("display_name", ""),
        ("display_name", "я" * 51),
        ("display_name", "Имя  Имя"),
        ("display_name", "Имя!"),
        ("display_name", "Имя\nИмя"),
        ("email", ""),
        ("email", "a@b"),
        ("email", "name@@example.test"),
        ("email", "x" * 65 + "@example.test"),
        ("email", "a b@example.test"),
        ("password", "Abcd!12"),
        ("password", "A1!" + "x" * 62),
        ("password", "abcdefgh1"),
        ("password", "abcdefg!"),
        ("password", "1234567!"),
        ("password", "Abcd 1!2"),
        ("password", "Абвг1!23"),
        ("password_repeat", "sample$4Pass"),
        ("password_repeat", ""),
    ],
)
async def test_registration_rejects_invalid_fields(app, field, value):
    client = await app.client()
    body = account()
    if value is None:
        del body[field]
    else:
        body[field] = value
        if field == "password":
            body["password_repeat"] = value
    error = json_result(await client.post("/api/auth/register", json=body), 400)[
        "error"
    ]
    assert error["fields"][field]
    assert await app.rows("SELECT count(*) FROM fine_user") == [(0,)]


@pytest.mark.fs("F_Auth_7")
@pytest.mark.parametrize(
    ("username", "name", "password"),
    [("a.b", "Я", "Abcd!123"), ("x" * 30, "Я" * 50, "A1!" + "x" * 61)],
)
async def test_registration_accepts_inclusive_valid_boundaries(
    app, username, name, password
):
    client = await app.client()
    response = await client.post(
        "/api/auth/register",
        json=account(
            username=f" {username} ",
            display_name=f" {name} ",
            password=password,
            password_repeat=password,
        ),
    )
    user = json_result(response, 201)["user"]
    assert (user["username"], user["display_name"]) == (username, name)
    assert (await client.get("/api/profile/me")).status_code == 401


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param(
            "username", "SAMPLE-USER", id="username", marks=pytest.mark.fs("F_Auth_4")
        ),
        pytest.param(
            "email", "SAMPLE@EXAMPLE.TEST", id="email", marks=pytest.mark.fs("F_Auth_5")
        ),
    ],
)
async def test_case_insensitive_registration_conflicts(app, field, value):
    await app.seed(users={"sample-user": {"email": "sample@example.test"}})
    client = await app.client()
    body = account(username="other", email="other@example.test") | {field: value}
    error = json_result(await client.post("/api/auth/register", json=body), 400)[
        "error"
    ]
    assert list(error["fields"]) == [field]
    assert await app.rows("SELECT username, email FROM fine_user") == [
        ("sample-user", "sample@example.test")
    ]


@pytest.mark.fs("F_Auth_10")
async def test_login_and_logout_revoke_the_session(app):
    await app.seed(users={"owner": {}})
    client = await app.client()
    assert (await client.get("/api/profile/me")).status_code == 401
    json_result(
        await client.post(
            "/api/auth/login", json={"username": "owner", "password": PASSWORD}
        ),
        200,
    )
    set_csrf(client)
    session = client.cookies["sessionid"]
    assert json_result(await client.get("/api/profile/me"), 200)["username"] == "owner"
    assert (await client.post("/api/auth/logout")).status_code == 204
    assert (await client.get("/api/profile/me")).status_code == 401
    old = await app.client(csrf=False)
    old.cookies.set("sessionid", session)
    assert (await old.get("/api/profile/me")).status_code == 401


@pytest.mark.parametrize(
    ("blocked", "password", "status", "text"),
    [
        pytest.param(
            False,
            "Incorrect$1",
            401,
            "Неверное имя пользователя или пароль",
            id="wrong-password",
            marks=pytest.mark.fs("F_Auth_9"),
        ),
        pytest.param(
            True,
            PASSWORD,
            403,
            "Учётная запись заблокирована",
            id="blocked",
            marks=pytest.mark.fs("F_Auth_12"),
        ),
    ],
)
async def test_failed_login_leaves_protected_actions_unavailable(
    app, blocked, password, status, text
):
    await app.seed(users={"owner": {"is_blocked": blocked}})
    client = await app.client()
    result = await client.post(
        "/api/auth/login", json={"username": "owner", "password": password}
    )
    assert json_result(result, status)["error"]["message"] == text
    assert (await client.get("/api/profile/me")).status_code == 401
    assert await app.rows("SELECT count(*) FROM django_session") == [(0,)]


@pytest.mark.fs("F_Profile_2")
@pytest.mark.parametrize(
    ("name", "valid"),
    [
        (" Я ", True),
        ("я" * 50, True),
        ("я" * 51, False),
        ("", False),
        ("Два  слова", False),
    ],
)
async def test_profile_display_name_uses_registration_rules(app, name, valid):
    await app.seed(users={"owner": {}})
    client = await app.client("owner")
    result = await client.patch("/api/profile/me", json={"display_name": name})
    json_result(result, 200 if valid else 400)
    assert json_result(await client.get("/api/profile/me"), 200)["display_name"] == (
        name.strip() if valid else "Owner"
    )


@pytest.mark.fs("F_Profile_3")
@pytest.mark.parametrize(
    ("size", "format", "valid"),
    [
        ((128, 128), "PNG", True),
        ((4096, 128), "JPEG", True),
        ((128, 128), "WEBP", True),
        ((127, 128), "PNG", False),
        ((128, 4097), "PNG", False),
        ((128, 128), "GIF", False),
        ((128, 128), "corrupt", False),
        ((128, 128), "oversize", False),
    ],
)
async def test_avatar_validation_preserves_prior_file(app, size, format, valid):
    await app.seed(users={"owner": {}})
    client = await app.client("owner")
    path = "/profile/edit/about"
    first = await client.post(
        path,
        data={"first_name": "Owner"},
        files={"avatar": ("prior.png", image(), "image/png")},
    )
    assert first.is_redirect, first.status_code
    previous = json_result(await client.get("/api/profile/me"), 200)["avatar_url"]
    assert previous and (await client.get(previous)).content == image()
    content = (
        b"invalid"
        if format == "corrupt"
        else (
            image(size) + b"x" * (3 * 1024**2)
            if format == "oversize"
            else image(size, format, "red")
        )
    )
    extension = {"corrupt": "png", "oversize": "png", "jpeg": "jpg"}.get(
        format.lower(), format.lower()
    )
    result = await client.post(
        path,
        data={"first_name": "Owner"},
        files={"avatar": (f"new.{extension}", content)},
    )
    current = json_result(await client.get("/api/profile/me"), 200)["avatar_url"]
    if valid:
        assert result.is_redirect and current != previous
        assert (await client.get(current)).content == content
    else:
        assert result.status_code == 200 and current == previous
        assert "invalid-feedback" in result.text
        assert (await client.get(previous)).content == image()


@pytest.mark.fs("F_Auth_8")
async def test_valid_credentials_grant_only_the_named_actor_access(app):
    seeded = await app.seed(users={"owner": {}, "other": {}})
    owner, other = [await app.client(name) for name in ("owner", "other")]
    for name, client in (("owner", owner), ("other", other)):
        profile = json_result(await client.get("/api/profile/me"), 200)
        assert profile["username"] == name and profile["id"] == seeded["users"][name]
    assert owner.cookies["sessionid"] != other.cookies["sessionid"]
