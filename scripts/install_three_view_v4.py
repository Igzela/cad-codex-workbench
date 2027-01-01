"""Install the pinned professional preview outside Workbench's interpreter."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

URL = "https://github.com/wyhqyhyyzyq/step-three-view-toolkit/releases/download/v4.0.0-preview.1/step-three-view-v4-part-machining-1.5.15-preview.zip"
SHA256 = "6bf20b53cfd05e6078a54e8877e23ac3497f53d129a12aaacdf41cad602170cc"


def install(dest, fonts, archive=None):
    dest = dest.resolve()
    if dest.exists():
        raise FileExistsError(f"Use a new install directory: {dest}")
    with tempfile.TemporaryDirectory() as tmp:
        if archive is None:
            archive = Path(tmp) / "v4.zip"
            with urlopen(URL, timeout=120) as response:
                archive.write_bytes(response.read(29155847))
        with archive.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != SHA256:
                raise ValueError("V4 1.5.15 archive SHA-256 mismatch")
        with ZipFile(archive) as bundle:
            for name in bundle.namelist():
                if not (dest / name).resolve().is_relative_to(dest):
                    raise ValueError("Invalid archive path")
            dest.mkdir(parents=True, exist_ok=False)
            bundle.extractall(dest)
    installer, = dest.rglob("install-part-machining.py")
    args = [sys.executable, "-B", str(installer), "--no-runtime-install"]
    for path in fonts:
        args.extend(["--font-dir", str(path.resolve(strict=True))])
    subprocess.run(args, cwd=installer.parent, check=True)
    print(f"V4 root: {installer.parent}")
    return installer.parent


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--archive", type=Path, help="Official ZIP already on disk")
    parser.add_argument("--font-dir", type=Path, action="append", default=[])
    args = parser.parse_args()
    install(args.dest, args.font_dir, args.archive)
