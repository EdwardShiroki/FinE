import subprocess
import sys

import pytest

pytestmark = pytest.mark.unit


@pytest.mark.fs("F_Feed_5")
@pytest.mark.parametrize(
    ("point", "distance"),
    [((0, 0), 0), ((0, 90), 10007.5572), ((90, 0), 10007.5572), ((0, 180), 20015.1144)],
)
def test_distance_between_known_points(point, distance):
    # The API module needs a Django registry. Initialize it only in this
    # disposable unit process, outside the pytest worker's shared registry.
    code = (
        "import os; os.environ['DJANGO_SETTINGS_MODULE']='fine_project.settings'; "
        "import django; django.setup(); from fine.api import haversine; "
        "import sys; print(haversine(0, 0, float(sys.argv[1]), float(sys.argv[2])))"
    )
    value = subprocess.check_output(
        [sys.executable, "-c", code, *map(str, point)],
        text=True,
        timeout=10,
    )
    assert float(value) == pytest.approx(distance, abs=0.0001)
