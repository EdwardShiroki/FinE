import asyncio
import time

import pytest

from acceptance.app import PASSWORD, redis_admin
from acceptance.scenarios import json_result

pytestmark = pytest.mark.api


@pytest.mark.fs("NF_Sec_2")
async def test_user_quota_counts_requests_across_two_sessions_and_preserves_state(app):
    await app.seed(users={"owner": {}, "other": {}})
    first, second, other = [
        await app.client(name) for name in ("owner", "owner", "other")
    ]
    for index in range(60):
        client = first if index % 2 == 0 else second
        assert (await client.get("/api/profile/me")).status_code == 200
    limited = await second.post("/api/groups", json={"title": "Сверх лимита"})
    assert json_result(limited, 429)["error"]["code"] == "rate_limited"
    assert (await other.get("/api/profile/me")).status_code == 200
    assert await app.rows("SELECT count(*) FROM fine_usergroups") == [(0,)]


@pytest.mark.fs("NF_Sec_3")
async def test_guest_quota_is_shared_across_cookie_jars_for_one_ip(app):
    first, second = [await app.client(csrf=False) for _ in range(2)]
    for index in range(60):
        client = first if index % 2 == 0 else second
        assert (await client.get("/api/profile/me")).status_code == 401
    assert (await first.get("/api/profile/me")).status_code == 429
    assert (await second.get("/api/profile/me")).status_code == 429
    assert (await first.get("/fine/static/css/base.css")).status_code == 200


@pytest.mark.fs("NF_Sec_2")
async def test_rolling_window_is_measured_in_real_seconds(app):
    await app.seed(users={"owner": {}})
    user = await app.client("owner")
    # Put 59 requests immediately before a real wall-clock minute boundary,
    # then consume the last slot after it. A fixed per-minute counter would
    # incorrectly accept the 61st request.
    now = time.time()
    boundary = (int(now) // 60 + 1) * 60
    if boundary - now < 6:
        boundary += 60
    await asyncio.sleep(max(0, boundary - 6 - time.time()))
    for _ in range(59):
        assert (await user.get("/api/profile/me")).status_code == 200
    last_early_request = time.monotonic()
    if time.time() >= boundary:
        from acceptance.traceability import InfrastructureError

        raise InfrastructureError("Runner missed the pre-boundary request window")
    await asyncio.sleep(max(0, boundary + 0.1 - time.time()))
    assert (await user.get("/api/profile/me")).status_code == 200
    assert (await user.get("/api/profile/me")).status_code == 429
    await asyncio.sleep(max(0, 60.2 - (time.monotonic() - last_early_request)))
    assert (await user.get("/api/profile/me")).status_code == 200


async def block_login(app, *, ttl=900, surface="api"):
    await app.seed(users={"owner": {}, "other": {}})
    guest = await app.client()
    for _ in range(10):
        result = await login_request(guest, surface, "Wrong$1Pass")
        if surface == "api":
            assert json_result(result, 401)["error"]["code"] == "invalid_credentials"
        else:
            assert (
                result.status_code == 200
                and "Неверное имя пользователя или пароль" in result.text
            )
    key = f"{app.name}:1:login-block:127.0.0.1:owner"
    async with redis_admin() as redis:
        remaining_ms = await redis.pttl(key)
    assert (ttl - 1) * 1000 < remaining_ms <= ttl * 1000, remaining_ms
    return guest, key


async def login_request(client, surface, password):
    credentials = {"username": "owner", "password": password}
    if surface == "html":
        return await client.post("/login/", data=credentials)
    return await client.post("/api/auth/login", json=credentials)


@pytest.mark.fs("NF_Sec_4")
async def test_tenth_failed_login_blocks_only_the_same_ip_and_username(app):
    guest, _ = await block_login(app)
    result = await guest.post(
        "/api/auth/login", json={"username": "owner", "password": PASSWORD}
    )
    assert json_result(result, 429)["error"]["code"] == "login_rate_limited"
    other = await app.client("other")
    assert json_result(await other.get("/api/profile/me"), 200)["username"] == "other"


@pytest.mark.fs("NF_Sec_4")
@pytest.mark.parametrize("surface", ["api", "html"])
async def test_login_block_expires_after_configured_interval(app_factory, surface):
    ttl = 3
    async with app_factory(login_block_ttl=ttl) as app:
        guest, key = await block_login(app, ttl=ttl, surface=surface)
        assert (await login_request(guest, surface, PASSWORD)).status_code == 429
        async with asyncio.timeout(ttl + 2), redis_admin() as redis:
            while await redis.pttl(key) != -2:
                await asyncio.sleep(0.05)
        accepted = await login_request(guest, surface, PASSWORD)
        if surface == "api":
            assert json_result(accepted, 200)["user"]["username"] == "owner"
        else:
            assert accepted.is_redirect, accepted.status_code
        assert (await guest.get("/api/profile/me")).json()["username"] == "owner"
