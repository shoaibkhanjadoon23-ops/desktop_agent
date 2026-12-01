"""Settings and local storage paths for the HRPro desktop agent."""
import json
import os
import sys
from pathlib import Path

# ⚠️ Set this to your backend URL BEFORE building the installer (or set HRPRO_SERVER_URL on the PC).
SERVER_URL = os.getenv("HRPRO_SERVER_URL", "https://hrhiringpro-hrpro.hf.space").rstrip("/")
PORTAL_URL = os.getenv("HRPRO_PORTAL_URL", "")        # optional: your employee portal page, opened from the tray menu

APP_NAME = "HRProAgent"
AGENT_VERSION = "1.0.0"
SAMPLE_SECONDS = 60            # one activity sample per minute
UPLOAD_EVERY_SECONDS = 60      # also acts as the shift heartbeat
CONFIG_REFRESH_SECONDS = 300
AUTO_START_SHIFT = True        # start the shift timer when the employee signs in to the agent
QUEUE_MAX_SAMPLES = 5000       # about 3.5 days of minutes if the PC is offline
SINGLE_INSTANCE_PORT = 48621


def data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.getenv("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    d = base / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_local() -> dict:
    try:
        return json.loads((data_dir() / "config.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_local(values: dict):
    cur = load_local()
    cur.update(values)
    (data_dir() / "config.json").write_text(json.dumps(cur), encoding="utf-8")
