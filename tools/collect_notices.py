"""Collect redistribution notices from the exact Windows build environment."""
import importlib.metadata
from pathlib import Path
import re
import shutil
import sys

bundle = Path(sys.argv[1])
target = bundle / "third-party-licenses"
target.mkdir(exist_ok=True)

for project in ("Pillow", "psutil", "pywin32", "PyInstaller"):
    distribution = importlib.metadata.distribution(project)
    notices = [file for file in distribution.files
               if ".dist-info" in file.parts[0] and re.match(r"license|copying", file.name, re.I)]
    if not notices:
        raise RuntimeError(f"No redistribution notice found for {project}")
    for number, file in enumerate(notices, 1):
        shutil.copyfile(distribution.locate_file(file), target / f"{project}-{number}.txt")

shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", target / "CPython.txt")
for part in ("Tcl", "Tk"):
    shutil.copyfile(Path(__file__).resolve().parents[1] / "licenses" / f"{part}-8.6.15.txt",
                    target / f"{part}.txt")

for name in ("OpenSSL-3.0.16.txt", "libffi-3.4.4.txt", "zlib-1.3.1.txt"):
    shutil.copyfile(Path(__file__).resolve().parents[1] / "licenses" / name, target / name)
