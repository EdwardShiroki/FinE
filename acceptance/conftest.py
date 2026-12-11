import os
from pathlib import Path

import pytest

from acceptance.app import spawn_app
from acceptance.reporting import Matrix, artifact_dir
from acceptance.run import verify_namespace


@pytest.fixture
def artifacts(request):
    if not os.getenv("FINE_AT_OUTPUT"):
        pytest.fail(
            "Start network acceptance with the locked Pixi tasks", pytrace=False
        )
    path = artifact_dir(Path(os.environ["FINE_AT_OUTPUT"]), request.node.nodeid)
    path.mkdir(exist_ok=True)
    (path / "nodeid.txt").write_text(request.node.nodeid + "\n")
    return path


@pytest.fixture
def isolated():
    verify_namespace(os.environ["FINE_AT_PARENT_PID_NS"])


@pytest.fixture
def app_factory(artifacts, isolated):
    def make(**kwargs):
        return spawn_app(artifacts, **kwargs)

    return make


@pytest.fixture
async def app(app_factory, request):
    marker = request.node.get_closest_marker("geocoder")
    async with app_factory(
        geocoding=marker is not None,
        secure=bool(request.node.get_closest_marker("e2e")),
    ) as instance:
        yield instance


def pytest_configure(config):
    config.addinivalue_line("markers", "geocoder: start the local Yandex HTTPS service")
    mode = os.getenv("FINE_AT_MODE")
    expression = {"api": "api or unit or infra and not e2e", "e2e": "e2e"}.get(mode)
    if expression:
        requested = config.option.markexpr
        config.option.markexpr = (
            f"({expression}) and ({requested})" if requested else expression
        )
    config.pluginmanager.register(Matrix(), "fine-matrix")
