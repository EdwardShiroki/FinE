"""Local HTTPS listeners and a CONNECT proxy with an exact destination allowlist."""

import asyncio
import base64
import contextlib
import hashlib
import ssl
import subprocess
from dataclasses import dataclass
from pathlib import Path

from aiohttp import web


@dataclass(frozen=True)
class Certificate:
    ca: Path
    chain: Path
    key: Path
    spki: str

    def ssl_context(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.chain, self.key)
        return context


def make_certificate(root, hosts):
    ca, ca_key = root / "ca.pem", root / "ca.key"
    leaf, leaf_key, csr = root / "leaf.pem", root / "leaf.key", root / "leaf.csr"
    extensions = root / "extensions.cnf"
    extensions.write_text(
        "basicConstraints=critical,CA:FALSE\n"
        "extendedKeyUsage=serverAuth\n"
        "subjectAltName="
        + ",".join(
            ("IP:" if host == "127.0.0.1" else "DNS:") + host for host in sorted(hosts)
        )
        + "\n"
    )

    def openssl(*args, data=None):
        return subprocess.run(
            ["openssl", *args],
            input=data,
            capture_output=True,
            check=True,
            timeout=8,
        ).stdout

    openssl(
        "req",
        "-new",
        "-x509",
        "-nodes",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:prime256v1",
        "-days",
        "1",
        "-subj",
        "/CN=FinE Acceptance CA",
        "-keyout",
        ca_key,
        "-out",
        ca,
    )
    openssl(
        "req",
        "-new",
        "-nodes",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:prime256v1",
        "-subj",
        "/CN=FinE Acceptance",
        "-keyout",
        leaf_key,
        "-out",
        csr,
    )
    openssl(
        "x509",
        "-req",
        "-in",
        csr,
        "-CA",
        ca,
        "-CAkey",
        ca_key,
        "-CAcreateserial",
        "-out",
        leaf,
        "-days",
        "1",
        "-extfile",
        extensions,
    )
    public = openssl("pkey", "-in", leaf_key, "-pubout", "-outform", "DER")
    spki = base64.b64encode(hashlib.sha256(public).digest()).decode()
    return Certificate(ca, leaf, leaf_key, spki)


@contextlib.asynccontextmanager
async def https_server(application, certificate):
    runner = web.AppRunner(application, shutdown_timeout=0.25)
    await runner.setup()
    try:
        site = web.TCPSite(
            runner, "127.0.0.1", 0, ssl_context=certificate.ssl_context()
        )
        await site.start()
        yield runner.addresses[0][1]
    finally:
        await runner.cleanup()


async def pump(reader, writer):
    while chunk := await reader.read(64 * 1024):
        writer.write(chunk)
        await writer.drain()


@contextlib.asynccontextmanager
async def connect_proxy(allowed, journal):
    tasks = set()

    async def proxy(reader, writer):
        active = asyncio.current_task()
        tasks.add(active)
        remote = None
        try:
            request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
            first, *_ = request.split(b"\r\n")
            method, authority, _ = first.decode("ascii").split(" ", 2)
            target = allowed.get(authority) if method == "CONNECT" else None
            with journal.open("a") as out:
                out.write(
                    f"{method} {authority} {'allowed' if target else 'blocked'}\n"
                )
            if target is None:
                writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
                return
            upstream, remote = await asyncio.open_connection("127.0.0.1", target)
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
            async with asyncio.TaskGroup() as transfers:
                first = transfers.create_task(pump(reader, remote))
                second = transfers.create_task(pump(upstream, writer))
                _, pending = await asyncio.wait(
                    {first, second}, return_when=asyncio.FIRST_COMPLETED
                )
                for task in pending:
                    task.cancel()
        except (OSError, ValueError, EOFError, TimeoutError, asyncio.LimitOverrunError):
            pass
        except ExceptionGroup as errors:
            _, unexpected = errors.split(OSError)
            if unexpected:
                raise unexpected
        finally:
            for stream in (writer, remote):
                if stream is not None:
                    stream.close()
                    with contextlib.suppress(OSError, TimeoutError):
                        await asyncio.wait_for(stream.wait_closed(), 0.25)
            tasks.discard(active)

    server = await asyncio.start_server(proxy, "127.0.0.1", 0, limit=8192)
    async with server:
        try:
            yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        finally:
            for task in tuple(tasks):
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
