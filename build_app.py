"""Builds the double-click app for whatever computer runs it (Windows -> Hoops Sim.exe, Mac -> Hoops Sim.app).
GitHub runs this automatically for both (see .github/workflows/build.yml). You can also run it yourself:
    pip install pygame pyinstaller
    python build_app.py
The app ends up in the dist folder."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

args = [sys.executable, "-m", "PyInstaller", "hoops_game.py",
        "--name", "Hoops Sim", "--windowed", "--noconfirm", "--clean",
        "--add-data", "data:data", "--add-data", "assets:assets",
        "--exclude-module", "pkg_resources"]       # pygame only uses it optionally; it breaks some builds
if sys.platform == "win32":
    args.append("--onefile")            # one .exe to send
subprocess.check_call(args)
print("done: look in the dist folder")
