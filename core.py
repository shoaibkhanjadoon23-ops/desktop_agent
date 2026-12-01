"""
Platform-independent core of the desktop agent (no OS hooks, so it is unit-tested).

  Aggregator    turns per-second observations into one activity sample per minute (COUNTS only)
  OfflineQueue  keeps samples on disk when the PC is offline and uploads them later
  ApiClient     talks to the HRPro backend as the signed-in employee
"""
import json
import os
import threading
import time
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional


class ApiError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


# ═════════════════════════ sampling ═══════════════════════════════════════════
class Aggregator:
    """
    Feed it input events (on_key/on_click/...: counts only, it never sees which key) and one tick() per second.
    Every `sample_seconds` ticks it emits a sample dict ready for the backend.
    """

    def __init__(self, sample_seconds: int = 60, idle_after: int = 120, clock: Callable[[], float] = time.time):
        self.sample_seconds, self.idle_after, self.clock = sample_seconds, idle_after, clock
        self.last_input = clock()
        self._reset()

    def _reset(self):
        self.keys = self.clicks = self.moves = self.scrolls = 0
        self.active = self.idle = self.ticks = 0
        self.app_seconds: Dict[str, int] = {}
        self.app_title: Dict[str, str] = {}
        self.started: Optional[float] = None

    # input events (counts only)
    def on_key(self):
        self.keys += 1
        self.last_input = self.clock()

    def on_click(self):
        self.clicks += 1
        self.last_input = self.clock()

    def on_move(self):
        self.moves += 1
        self.last_input = self.clock()

    def on_scroll(self):
        self.scrolls += 1
        self.last_input = self.clock()

    def tick(self, app: Optional[str], title: Optional[str], os_idle: Optional[float] = None) -> Optional[dict]:
        """One call per second while the shift is running. `os_idle` = seconds since last input according to the OS."""
        now = self.clock()
        if self.started is None:
            self.started = now - 1
        idle_for = os_idle if os_idle is not None else now - self.last_input
        is_active = idle_for <= self.idle_after
        if is_active:
            self.active += 1
            if app:
                self.app_seconds[app] = self.app_seconds.get(app, 0) + 1
                if title:
                    self.app_title[app] = title
        else:
            self.idle += 1
        self.ticks += 1
        return self._emit() if self.ticks >= self.sample_seconds else None

    def flush_partial(self, min_seconds: int = 10) -> Optional[dict]:
        """Shift paused/ended: emit what we have (if it is long enough to mean something) and start fresh."""
        if self.ticks >= min_seconds:
            return self._emit()
        self._reset()
        return None

    def _emit(self) -> dict:
        top = max(self.app_seconds, key=self.app_seconds.get) if self.app_seconds else None
        sample = {
            "ts": datetime.fromtimestamp(self.started, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "active_seconds": self.active, "idle_seconds": self.idle,
            "keystrokes": self.keys, "clicks": self.clicks, "mouse_moves": self.moves, "scrolls": self.scrolls,
            "app": top, "title": self.app_title.get(top) if top else None,
        }
        self._reset()
        return sample


# ═════════════════════════ offline queue ══════════════════════════════════════
class OfflineQueue:
    """Samples waiting to be uploaded. Persisted to disk so nothing is lost if the PC restarts or goes offline."""

    def __init__(self, path: str, max_items: int = 5000):
        self.path, self.max_items, self._lock = path, max_items, threading.Lock()
        self.items: List[dict] = []
        try:
            with open(path, encoding="utf-8") as f:
                self.items = json.load(f)[-max_items:]
        except Exception:
            self.items = []

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.items, f)
        os.replace(tmp, self.path)            # atomic: a crash never leaves a half-written file

    def push(self, sample: dict):
        with self._lock:
            self.items.append(sample)
            del self.items[:-self.max_items]
            self._save()

    def peek(self, n: int = 60) -> List[dict]:
        with self._lock:
            return list(self.items[:n])

    def ack(self, n: int):
        with self._lock:
            del self.items[:n]
            self._save()

    def __len__(self):
        return len(self.items)


# ═════════════════════════ API client ═════════════════════════════════════════
class ApiClient:
    def __init__(self, base_url: str, relogin: Optional[Callable[[], Optional[tuple]]] = None):
        import requests                        # imported here so the core can be tested without it
        self._rq = requests
        self.base, self.token, self.relogin = base_url.rstrip("/"), None, relogin
        self.session = requests.Session()

    def _headers(self):
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    def login(self, email: str, password: str) -> dict:
        r = self._send("POST", "/api/employee/login", json={"email": email, "password": password}, auth=False)
        self.token = r["access_token"]
        return r

    def _send(self, method: str, path: str, auth: bool = True, retry: bool = True, **kw):
        try:
            res = self.session.request(method, self.base + path, headers=self._headers() if auth else {}, timeout=25, **kw)
        except self._rq.RequestException as e:
            raise ApiError(0, f"Can't reach the server: {e.__class__.__name__}")
        if res.status_code == 401 and auth and retry and self.relogin:
            creds = self.relogin()
            if creds:
                self.login(*creds)
                return self._send(method, path, auth, False, **kw)
        try:
            data = res.json()
        except ValueError:
            data = {}
        if not res.ok:
            raise ApiError(res.status_code, str(data.get("detail") or f"HTTP {res.status_code}"))
        return data

    def get(self, path: str):
        return self._send("GET", path)

    def post(self, path: str, body: Optional[dict] = None):
        return self._send("POST", path, json=body or {})

    def upload(self, path: str, files: dict, data: Optional[dict] = None):
        return self._send("POST", path, files=files, data=data or {})
