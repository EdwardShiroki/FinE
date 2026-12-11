"""A Django process, PostgreSQL database and Redis ACL for one test variant."""

import asyncio
import contextlib
import json
import os
import re
import secrets
import signal
import socket
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg2
from psycopg2 import sql
from redis.asyncio import Redis

from acceptance.clock_install import CLOCK_LIBRARY
from acceptance.traceability import InfrastructureError

PASSWORD = "Sample$4Pass"
ID_PATTERN = re.compile(r"fine_at_[a-f0-9]{32}")


def pg_admin(statement, args=None, *, fetch=False):
    with contextlib.closing(
        psycopg2.connect(
            host=os.environ["FINE_AT_PG"], user="fine_admin", dbname="postgres"
        )
    ) as connection:
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute(statement, args)
            return cursor.fetchall() if fetch else None


async def drop_database(name):
    for query in ("DROP DATABASE IF EXISTS {} WITH (FORCE)", "DROP ROLE IF EXISTS {}"):
        await asyncio.to_thread(pg_admin, sql.SQL(query).format(sql.Identifier(name)))


async def configure_database(stack, name, password):
    stack.push_async_callback(drop_database, name)
    await asyncio.to_thread(
        pg_admin,
        sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(name)),
        (password,),
    )
    await asyncio.to_thread(
        pg_admin,
        sql.SQL("CREATE DATABASE {} OWNER {}").format(
            sql.Identifier(name), sql.Identifier(name)
        ),
    )
    await asyncio.to_thread(
        pg_admin,
        sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(
            sql.Identifier(name)
        ),
    )


def redis_admin():
    return Redis(
        host="127.0.0.1", port=int(os.environ["FINE_AT_REDIS_PORT"]), protocol=2
    )


async def drop_redis_namespace(name):
    async with redis_admin() as redis:
        await redis.execute_command("ACL", "DELUSER", name)
        keys = [key async for key in redis.scan_iter(match=f"{name}:*")]
        for start in range(0, len(keys), 500):
            await redis.delete(*keys[start : start + 500])


async def redis_namespace(stack, name, password):
    stack.push_async_callback(drop_redis_namespace, name)
    async with redis_admin() as redis:
        await redis.execute_command(
            "ACL",
            "SETUSER",
            name,
            "reset",
            "on",
            f">{password}",
            f"~{name}:*",
            "+ping",
            "+hello",
            "+select",
            "+get",
            "+mget",
            "+set",
            "+mset",
            "+del",
            "+expire",
            "+pexpire",
            "+persist",
            "+ttl",
            "+pttl",
            "+exists",
            "+incr",
            "+incrby",
            "+setnx",
            "+eval",
            "+zremrangebyscore",
            "+zcard",
            "+zadd",
            "+client|setinfo",
        )
    return f"redis://{name}:{password}@127.0.0.1:{os.environ['FINE_AT_REDIS_PORT']}/0"


async def stop_process(process):
    # A worker can outlive its master. The dedicated group includes both.
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    try:
        await asyncio.wait_for(process.wait(), 6)
    except TimeoutError:
        pass
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    await process.wait()


async def run_child(command, env, log, *, data=None, timeout=40):
    with log.open("ab") as errors:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            *command,
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=errors,
            start_new_session=True,
        )
        try:
            stdout, _ = await asyncio.wait_for(process.communicate(data), timeout)
        finally:
            if process.returncode is None:
                await stop_process(process)
        if process.returncode:
            if stdout:
                errors.write(stdout)
            raise InfrastructureError(
                f"{' '.join(command)} exited {process.returncode}; see {log}"
            )
        return stdout


def own_environment(name, password, redis_url, tmp, secure, login_block_ttl):
    env = {
        key: os.environ[key]
        for key in ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "FINE_AT_PG")
        if key in os.environ
    }
    env.update(
        DJANGO_SETTINGS_MODULE="acceptance.settings",
        FINE_AT_SECRET=secrets.token_urlsafe(),
        FINE_AT_ROLE=name,
        FINE_AT_DB=name,
        FINE_AT_PASSWORD=password,
        FINE_AT_REDIS_URL=redis_url,
        FINE_AT_CACHE_PREFIX=name,
        FINE_AT_MEDIA=str(tmp / "media"),
        FINE_AT_STATIC=str(Path(os.environ["FINE_AT_ROOT"]) / "static"),
        FINE_AT_SECURE="1" if secure else "0",
        LOGIN_BLOCK_TTL_SECONDS=str(login_block_ttl),
        debug="False",
    )
    return env


async def wait_http(url, proc):
    end = asyncio.get_running_loop().time() + 15
    async with httpx.AsyncClient(base_url=url, trust_env=False, timeout=0.5) as client:
        while proc.returncode is None and asyncio.get_running_loop().time() < end:
            try:
                response = await client.get("/fine/static/css/base.css")
                if (
                    response.status_code == 200
                    and "text/css" in response.headers["content-type"]
                ):
                    return
            except httpx.TransportError:
                pass
            await asyncio.sleep(0.06)
    raise InfrastructureError(
        f"FinE is not ready at {url}; Gunicorn exit {proc.returncode}"
    )


async def fixed_clock(env, stamp, log):
    library = CLOCK_LIBRARY
    if not library.is_file():
        raise InfrastructureError("libfaketimeMT is absent in the Pixi environment")
    env.update(
        LD_PRELOAD=str(library),
        FAKETIME=stamp,
        FAKETIME_DONT_FAKE_MONOTONIC="1",
        TZ="UTC",
    )
    probe = (
        "import time; from datetime import datetime; "
        "start=time.monotonic(); time.sleep(.025); "
        "print(datetime.now().strftime('%Y-%m-%d %H:%M:%S')); "
        "print(time.monotonic()-start)"
    )
    output = await run_child(["-c", probe], env, log, timeout=5)
    wall, elapsed = output.decode().strip().splitlines()
    if wall != stamp or not 0.015 < float(elapsed) < 2:
        raise InfrastructureError(
            f"libfaketime probe produced wall={wall!r}, monotonic={elapsed!r}"
        )


@dataclass
class TestApp:
    url: str
    env: dict = field(repr=False)
    name: str
    artifacts: Path
    stack: contextlib.AsyncExitStack
    process: asyncio.subprocess.Process
    geocoder: object = None

    async def client(self, username=None, *, csrf=True):
        client = await self.stack.enter_async_context(
            httpx.AsyncClient(
                base_url=self.url,
                trust_env=False,
                follow_redirects=False,
                timeout=28,
                event_hooks={"response": [self.record_response]},
            )
        )
        if csrf or username:
            await refresh_csrf(client)
        if username:
            response = await client.post(
                "/api/auth/login", json={"username": username, "password": PASSWORD}
            )
            if response.status_code != 200:
                raise InfrastructureError(
                    f"Login for seeded actor {username!r}: {response.status_code} {response.text}"
                )
            set_csrf(client)
        return client

    async def record_response(self, response):
        # Record HTTP evidence without logging request bodies or authentication cookies.
        with (self.artifacts / "http.jsonl").open("a") as out:
            out.write(
                json.dumps(
                    {
                        "method": response.request.method,
                        "path": response.request.url.path,
                        "status": response.status_code,
                        "location": response.headers.get("location"),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    async def seed(self, **data):
        output = await run_child(
            ["-m", "acceptance.seed"],
            self.env,
            self.artifacts / "seed.log",
            data=json.dumps(data).encode(),
        )
        return json.loads(output)

    async def rows(self, query, *parameters):
        def read():
            with contextlib.closing(
                psycopg2.connect(
                    host=self.env["FINE_AT_PG"],
                    user=self.name,
                    dbname=self.name,
                    password=self.env["FINE_AT_PASSWORD"],
                )
            ) as conn:
                conn.set_session(readonly=True)
                with conn.cursor() as cursor:
                    cursor.execute(query, parameters)
                    return cursor.fetchall()

        return await asyncio.to_thread(read)


def set_csrf(client):
    client.headers["X-CSRFToken"] = client.cookies["csrftoken"]


async def refresh_csrf(client):
    response = await client.get("/login/")
    if response.status_code != 200 or "csrftoken" not in client.cookies:
        raise InfrastructureError(
            f"CSRF bootstrap returned HTTP {response.status_code}"
        )
    set_csrf(client)


@contextlib.asynccontextmanager
async def spawn_app(
    artifacts,
    *,
    geocoding=False,
    frozen=None,
    migration=None,
    secure=False,
    login_block_ttl=900,
):
    async with contextlib.AsyncExitStack() as stack:
        name = f"fine_at_{uuid4().hex}"
        password = secrets.token_urlsafe()
        root = Path(os.environ["FINE_AT_ROOT"]) / os.getenv(
            "PYTEST_XDIST_WORKER", "controller"
        )
        root.mkdir(exist_ok=True)
        tmp = Path(
            stack.enter_context(
                tempfile.TemporaryDirectory(prefix=name + "-", dir=root)
            )
        )
        await configure_database(stack, name, password)
        redis_url = await redis_namespace(stack, name, password)
        env = own_environment(name, password, redis_url, tmp, secure, login_block_ttl)
        await run_child(
            migration or ["manage.py", "migrate", "--noinput"],
            env,
            artifacts / "migrate.log",
        )
        if frozen:
            await fixed_clock(env, frozen, artifacts / "clock.log")
        stub = None
        if geocoding:
            from acceptance.geocoder import serve_geocoder

            stub = await stack.enter_async_context(serve_geocoder(tmp, artifacts))
            env.update(https_proxy=stub.proxy_url, SSL_CERT_FILE=str(stub.ca))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(128)
            port = listener.getsockname()[1]
            with (artifacts / "backend.log").open("wb") as log:
                process = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-m",
                    "gunicorn",
                    "fine_project.asgi:application",
                    "--worker-class",
                    "uvicorn.workers.UvicornWorker",
                    "--bind",
                    f"fd://{listener.fileno()}",
                    "--workers",
                    "1",
                    "--access-logfile",
                    "-",
                    "--error-logfile",
                    "-",
                    "--timeout",
                    "45",
                    env=env,
                    pass_fds=(listener.fileno(),),
                    start_new_session=True,
                    stdout=log,
                    stderr=asyncio.subprocess.STDOUT,
                )
                (tmp / "process").write_text(str(process.pid))
                stack.push_async_callback(stop_process, process)
        url = f"http://127.0.0.1:{port}"
        await wait_http(url, process)
        yield TestApp(url, env, name, artifacts, stack, process, stub)


async def reap_worker(worker_id):
    root = Path(os.environ["FINE_AT_ROOT"]) / worker_id
    if not root.is_dir():
        return
    for tmp in root.iterdir():
        name = tmp.name.split("-", 1)[0]
        if not ID_PATTERN.fullmatch(name):
            continue
        pid = tmp / "process"
        if pid.exists():
            with contextlib.suppress(ProcessLookupError):
                os.killpg(int(pid.read_text()), signal.SIGKILL)
        await drop_redis_namespace(name)
        await drop_database(name)
        import shutil

        shutil.rmtree(tmp)
