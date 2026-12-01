"""
Build the installer for the OS you run this on:
    pip install -r requirements.txt
    python build.py
  Windows -> dist/HRProAgent.exe
  macOS   -> dist/HRProAgent.app  and  dist/HRProAgent.dmg
Set the server address first in config.py (SERVER_URL) or build with the HRPRO_SERVER_URL environment variable.
"""
import subprocess
import sys

hidden = ["pystray._win32", "pynput.keyboard._win32", "pynput.mouse._win32"] if sys.platform == "win32" else \
         ["pystray._darwin", "pynput.keyboard._darwin", "pynput.mouse._darwin", "objc", "AppKit", "Quartz"]
cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--name", "HRProAgent",
       "--windowed" if sys.platform == "darwin" else "--noconsole", "--onefile" if sys.platform == "win32" else "--onedir"]
for h in hidden:
    cmd += ["--hidden-import", h]
if sys.platform == "darwin":
    cmd += ["--osx-bundle-identifier", "com.hrpro.agent"]
cmd.append("agent.py")
subprocess.check_call(cmd)

if sys.platform == "darwin":
    subprocess.check_call(["hdiutil", "create", "-volname", "HRProAgent", "-srcfolder", "dist/HRProAgent.app", "-ov", "-format", "UDZO", "dist/HRProAgent.dmg"])
print("Done. Look in the dist folder.")
