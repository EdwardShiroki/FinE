"""Install the browser revision selected by the locked Playwright package."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BROWSERS = ROOT / ".pixi" / "chromium"


def browser_env():
    prefix = Path(sys.prefix)
    env = os.environ.copy()
    env["PLAYWRIGHT_BROWSERS_PATH"] = str(BROWSERS)
    env["LD_LIBRARY_PATH"] = str(prefix / "lib")
    return env


if __name__ == "__main__":
    raise SystemExit(
        subprocess.call(
            [sys.executable, "-m", "playwright", "install", "chromium", "--only-shell"],
            env=browser_env(),
        )
    )
