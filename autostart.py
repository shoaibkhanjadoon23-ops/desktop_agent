"""Start the agent automatically when the employee signs in to their computer."""
import os
import sys
from pathlib import Path

from config import APP_NAME

LABEL = "com.hrpro.agent"


def _command() -> list:
    if getattr(sys, "frozen", False):                # packaged by PyInstaller
        return [sys.executable]
    return [sys.executable, os.path.abspath(sys.argv[0])]


def is_enabled() -> bool:
    try:
        if sys.platform == "win32":
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                winreg.QueryValueEx(k, APP_NAME)
            return True
        if sys.platform == "darwin":
            return (Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist").exists()
    except Exception:
        pass
    return False


def set_enabled(on: bool) -> bool:
    try:
        if sys.platform == "win32":
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE) as k:
                if on:
                    winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, " ".join(f'"{c}"' for c in _command()))
                else:
                    try:
                        winreg.DeleteValue(k, APP_NAME)
                    except FileNotFoundError:
                        pass
            return True
        if sys.platform == "darwin":
            plist = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
            if on:
                args = "".join(f"<string>{c}</string>" for c in _command())
                plist.parent.mkdir(parents=True, exist_ok=True)
                plist.write_text(f'<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">'
                                 f'<plist version="1.0"><dict><key>Label</key><string>{LABEL}</string><key>ProgramArguments</key><array>{args}</array>'
                                 f'<key>RunAtLoad</key><true/></dict></plist>', encoding="utf-8")
            elif plist.exists():
                plist.unlink()
            return True
    except Exception:
        pass
    return False
