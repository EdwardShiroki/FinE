import asyncio
import os
import signal
import socket
import sys
from pathlib import Path

import pytest
from redis.asyncio import Redis
from redis.exceptions import NoPermissionError

from acceptance.app import pg_admin, redis_admin
from acceptance.traceability import InfrastructureError

pytestmark = pytest.mark.infra


def resources():
    return set(
        pg_admin(
            "SELECT datname FROM pg_database WHERE datname LIKE 'fine_at_%'", fetch=True
        )
    )


async def test_two_apps_have_separate_sockets_databases_sessions_and_cache(app_factory):
    async with app_factory() as first, app_factory() as second:
        assert first.url != second.url
        assert first.name != second.name
        await asyncio.gather(
            first.seed(users={"alice": {}}), second.seed(users={"bob": {}})
        )
        one, two = await asyncio.gather(first.client("alice"), second.client("bob"))
        assert (await one.get("/api/profile/me")).json()["username"] == "alice"
        assert (await two.get("/api/profile/me")).json()["username"] == "bob"
        foreign_session = one.cookies["sessionid"]
        two.cookies.clear()
        two.cookies.set("sessionid", foreign_session)
        assert (await two.get("/api/profile/me")).status_code == 401
        async with Redis.from_url(first.env["FINE_AT_REDIS_URL"], protocol=2) as redis:
            key = f"{first.name}:sentinel"
            await redis.set(key, "one")
            with pytest.raises(NoPermissionError):
                await redis.get(f"{second.name}:sentinel")
        async with redis_admin() as redis:
            one_key = f"{first.name}:*"
            assert any([key async for key in redis.scan_iter(match=one_key)])
    assert (first.name,) not in resources()
    assert (second.name,) not in resources()
    async with redis_admin() as redis:
        assert not [key async for key in redis.scan_iter(match=f"{first.name}:*")]


async def test_migration_failure_releases_resources(app_factory, artifacts):
    probe = "import os,sys; print(os.environ['FINE_AT_DB']); sys.exit(9)"
    with pytest.raises(InfrastructureError, match="exited 9"):
        async with app_factory(migration=["-c", probe]):
            pytest.fail("App reached readiness after the failed migration")
    name = (artifacts / "migrate.log").read_text().strip()
    assert name.startswith("fine_at_")
    assert (name,) not in resources()
    assert not pg_admin("SELECT 1 FROM pg_roles WHERE rolname=%s", (name,), fetch=True)
    async with redis_admin() as redis:
        assert name not in await redis.acl_users()


async def test_namespace_rejects_external_network(isolated):
    assert not Path("/proc/net/route").read_text().splitlines()[1:]
    assert os.getpid() > 0


async def test_crashed_xdist_worker_releases_its_live_app(
    artifacts, tmp_path, isolated
):
    frozen_root = Path(os.environ["FINE_AT_ROOT"]) / "crash-rehearsal"
    frozen_root.mkdir(exist_ok=True)
    (frozen_root / "static").symlink_to(
        Path(os.environ["FINE_AT_ROOT"]) / "static", target_is_directory=True
    )
    child_output = artifacts / "crash-rehearsal"
    child_output.mkdir(exist_ok=True)
    manifest = child_output / "app"
    probe = tmp_path / "test_crash_in_worker.py"
    probe.write_text(
        "import os\n"
        "from pathlib import Path\n"
        "from acceptance.app import spawn_app\n"
        "async def test_worker_crash():\n"
        "    target = Path(os.environ['FINE_CRASH_MANIFEST'])\n"
        "    async with spawn_app(target.parent) as app:\n"
        "        target.write_text(f'{app.name} {app.url} {app.process.pid}')\n"
        "        os._exit(73)\n"
    )
    env = os.environ | {
        "FINE_AT_OUTPUT": str(child_output),
        "FINE_AT_ROOT": str(frozen_root),
        "FINE_CRASH_MANIFEST": str(manifest),
        "FINE_AT_MODE": "all",
    }
    # Keep the inner worker's namespace and data services. Its independent
    # pytest controller must notice the loss and reap the per-worker resources.
    with (artifacts / "xdist-crash.log").open("w") as log:
        process = await asyncio.create_subprocess_exec(
            *[
                sys.executable,
                "-m",
                "pytest",
                "-c",
                str(Path(__file__).resolve().parents[2] / "pytest.ini"),
                "-p",
                "pytest_asyncio.plugin",
                "-p",
                "xdist.plugin",
                "-p",
                "acceptance.conftest",
                "-n",
                "2",
                "--max-worker-restart=0",
                "-q",
                str(probe),
            ],
            env=env,
            stdout=log,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            code = await asyncio.wait_for(process.wait(), 35)
        finally:
            if process.returncode is None:
                os.killpg(process.pid, signal.SIGKILL)
                await process.wait()
    assert code == 1, (artifacts / "xdist-crash.log").read_text()
    name, url, pid = manifest.read_text().split()
    assert (name,) not in resources()
    assert not pg_admin("SELECT 1 FROM pg_roles WHERE rolname=%s", (name,), fetch=True)
    async with redis_admin() as redis:
        assert name not in await redis.acl_users()
        assert not [key async for key in redis.scan_iter(match=f"{name}:*")]
    assert not any(path.name.startswith(name) for path in frozen_root.glob("gw*/*"))
    with socket.socket() as connection:
        assert connection.connect_ex(("127.0.0.1", int(url.rsplit(":", 1)[1]))) != 0
    pid_file = Path(f"/proc/{pid}/cmdline")
    assert not pid_file.exists() or not pid_file.read_bytes()
