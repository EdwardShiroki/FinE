"""Build the pinned libfaketime release with the Pixi toolchain."""

import hashlib
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

from acceptance.browser_install import ROOT

SOURCE = "https://codeload.github.com/wolfcw/libfaketime/tar.gz/refs/tags/v0.9.12"
SHA256 = "4fc32218697c052adcdc5ee395581f2554ca56d086ac817ced2be0d6f1f8a9fa"
CLOCK_LIBRARY = ROOT / ".pixi" / "faketime-0.9.12" / "libfaketimeMT.so.1"


def install():
    if CLOCK_LIBRARY.is_file():
        return
    CLOCK_LIBRARY.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CLOCK_LIBRARY.parent) as tmp:
        tmp = Path(tmp)
        with urlopen(SOURCE, timeout=30) as source:
            data = source.read(1024**2)
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise RuntimeError(
                "The libfaketime source archive failed SHA-256 verification"
            )
        archive = tmp / "source.tar.gz"
        archive.write_bytes(data)
        with tarfile.open(archive, "r:gz") as source:
            source.extractall(tmp, filter="data")
        src = tmp / "libfaketime-0.9.12" / "src"
        subprocess.run(
            ["make", "-C", str(src), "libfaketimeMT.so.1"], check=True, timeout=90
        )
        library = tmp / CLOCK_LIBRARY.name
        shutil.copyfile(src / CLOCK_LIBRARY.name, library)
        library.replace(CLOCK_LIBRARY)


if __name__ == "__main__":
    install()
