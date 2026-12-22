"""Compatibility entrypoint for Streamlit deployments.

Runs the repository's app.py directly. If an older deployment still points here
with only voltshadow_release.zip present, unpacks the zip and runs app.py from it.
"""
import os
import runpy
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
app_file = ROOT / "app.py"

if app_file.exists():
    os.chdir(ROOT)
else:
    OUT = ROOT / "_unpacked"
    if not OUT.exists():
        zpath = next(ROOT.glob("*.zip"))
        with zipfile.ZipFile(zpath, "r") as z:
            z.extractall(OUT)
    app_file = next(OUT.rglob("app.py"))
    os.chdir(app_file.parent)

if str(app_file.parent) not in sys.path:
    sys.path.insert(0, str(app_file.parent))

runpy.run_path(str(app_file), run_name="__main__")
