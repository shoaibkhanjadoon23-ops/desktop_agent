"""
HRPro desktop agent (Windows + macOS).

Signs in as the employee, starts/syncs the shift timer, and while the shift is RUNNING (not on break, not after
the shift) records activity COUNTS: active vs idle time, number of key presses / clicks / scrolls / mouse moves,
the front application and optional screenshots. It never records which keys are pressed.
Tracking only starts after the employee accepts the consent notice. A tray icon is always visible while running.
"""
import io
import socket
import sys
import threading
import time
import webbrowser

import autostart
import config
import sysinfo
from core import Aggregator, ApiClient, ApiError, OfflineQueue

KEYRING_SERVICE = config.APP_NAME


# ═════════════════════════ small helpers ══════════════════════════════════════
def get_saved_password(email: str):
    try:
        import keyring
        return keyring.get_password(KEYRING_SERVICE, email)
    except Exception:
        return None


def save_password(email: str, pw: str):
    try:
        import keyring
        keyring.set_password(KEYRING_SERVICE, email, pw)
    except Exception:
        pass


def forget_password(email: str):
    try:
        import keyring
        keyring.delete_password(KEYRING_SERVICE, email)
    except Exception:
        pass


def single_instance():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", config.SINGLE_INSTANCE_PORT))
        s.listen(1)
        return s                                   # keep a reference so the port stays bound
    except OSError:
        return None


def tray_image(color: str):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((6, 6, 58, 58), fill=color)
    d.ellipse((22, 22, 42, 42), fill="white")
    return img


# ═════════════════════════ dialogs (shown once, before the tray starts) ═══════
def login_dialog(prefill_email="", message=""):
    """Returns (email, password, remember) or None."""
    import tkinter as tk
    from tkinter import ttk
    result = {}
    root = tk.Tk()
    root.title("HRPro: sign in")
    root.resizable(False, False)
    frm = ttk.Frame(root, padding=20)
    frm.grid()
    ttk.Label(frm, text="Sign in with your work email", font=("", 12, "bold")).grid(columnspan=2, sticky="w")
    ttk.Label(frm, text="First time? Your password is your employee ID until you set a new one in the web portal.", wraplength=320, foreground="#555").grid(columnspan=2, sticky="w", pady=(2, 10))
    email, pw, remember = tk.StringVar(value=prefill_email), tk.StringVar(), tk.BooleanVar(value=True)
    ttk.Label(frm, text="Email").grid(row=2, column=0, sticky="w")
    e1 = ttk.Entry(frm, textvariable=email, width=34)
    e1.grid(row=2, column=1, pady=3)
    ttk.Label(frm, text="Password").grid(row=3, column=0, sticky="w")
    e2 = ttk.Entry(frm, textvariable=pw, show="•", width=34)
    e2.grid(row=3, column=1, pady=3)
    ttk.Checkbutton(frm, text="Keep me signed in on this computer", variable=remember).grid(row=4, columnspan=2, sticky="w", pady=4)
    err = ttk.Label(frm, text=message, foreground="#b91c1c", wraplength=320)
    err.grid(row=5, columnspan=2, sticky="w")

    def ok(*_):
        if email.get().strip() and pw.get():
            result["v"] = (email.get().strip(), pw.get(), remember.get())
            root.destroy()

    ttk.Button(frm, text="Sign in", command=ok).grid(row=6, column=1, sticky="e", pady=(8, 0))
    root.bind("<Return>", ok)
    (e2 if prefill_email else e1).focus_set()
    root.mainloop()
    return result.get("v")


def consent_dialog(collected, not_collected) -> bool:
    import tkinter as tk
    from tkinter import ttk
    ok = {"v": False}
    root = tk.Tk()
    root.title("Activity tracking notice")
    frm = ttk.Frame(root, padding=20)
    frm.grid()
    ttk.Label(frm, text="Your company tracks work activity during your shift", font=("", 12, "bold")).grid(sticky="w")
    ttk.Label(frm, text="\nCollected:", font=("", 10, "bold")).grid(sticky="w")
    ttk.Label(frm, text="\n".join("•  " + c for c in collected), wraplength=460, justify="left").grid(sticky="w")
    ttk.Label(frm, text="\nNever collected:", font=("", 10, "bold")).grid(sticky="w")
    ttk.Label(frm, text="\n".join("•  " + c for c in not_collected), wraplength=460, justify="left").grid(sticky="w")
    ttk.Label(frm, text="\nYou can review your own data, and who looked at it, in the web portal under “My activity”.\nThis app shows an icon in your system tray whenever it is running.", wraplength=460, foreground="#555").grid(sticky="w")
    row = ttk.Frame(frm)
    row.grid(sticky="e", pady=(12, 0))

    def accept():
        ok["v"] = True
        root.destroy()

    ttk.Button(row, text="Not now", command=root.destroy).grid(row=0, column=0, padx=6)
    ttk.Button(row, text="I understand and agree", command=accept).grid(row=0, column=1)
    root.mainloop()
    return ok["v"]


def info_dialog(title, text):
    import tkinter as tk
    from tkinter import messagebox
    r = tk.Tk()
    r.withdraw()
    messagebox.showinfo(title, text)
    r.destroy()


# ═════════════════════════ the agent ═════════════════════════════════════════
class Agent:
    def __init__(self):
        self.local = config.load_local()
        self.api = ApiClient(config.SERVER_URL, relogin=self._relogin)
        self.queue = OfflineQueue(str(config.data_dir() / "queue.json"), config.QUEUE_MAX_SAMPLES)
        self.agg = Aggregator(config.SAMPLE_SECONDS, 120)
        self.stop = threading.Event()
        self.state, self.online, self.mon = "not_started", True, None
        self.last_shot, self.last_cfg, self.icon, self._color = 0.0, 0.0, None, None
        self.employee = {}

    # ── sign-in ────────────────────────────────────────────────────────
    def _relogin(self):
        email = self.local.get("email")
        pw = get_saved_password(email) if email else None
        return (email, pw) if email and pw else None

    def sign_in(self) -> bool:
        creds, message = self._relogin(), ""
        while True:
            if creds is None:
                v = login_dialog(self.local.get("email", ""), message)
                if v is None:
                    return False
                creds = v[:2]
                remember = v[2]
            else:
                remember = True
            try:
                r = self.api.login(*creds)
                break
            except ApiError as e:
                message, creds = e.detail, None
                if self.local.get("email") and e.status == 401:     # wrong/old password only. Never on "offline".
                    forget_password(self.local["email"])
        if r.get("must_change_password"):
            info_dialog("HRPro", "Please set your own password in the web portal first, then start this app again.")
            if config.PORTAL_URL:
                webbrowser.open(config.PORTAL_URL)
            return False
        self.employee = r.get("employee", {})
        self.local["email"] = creds[0]
        config.save_local({"email": creds[0]})
        if remember:
            save_password(*creds)
        return True

    # ── server state ───────────────────────────────────────────────────
    def refresh_config(self):
        self.mon = self.api.get("/api/employee/monitoring/config")
        self.last_cfg = time.time()
        s = self.mon.get("settings", {})
        self.agg.idle_after = s.get("idle_threshold_seconds", 120)

    def ensure_consent(self) -> bool:
        if not self.mon or not self.mon.get("enabled") or self.mon.get("consent_accepted"):
            return True
        if consent_dialog(self.mon["collected"], self.mon["not_collected"]):
            self.api.post("/api/employee/monitoring/consent")
            self.mon["consent_accepted"] = True
            return True
        return False

    def apply_state(self, st: dict):
        self.state = st.get("state", "not_started")
        self.update_tray()

    def tracking(self) -> bool:
        return bool(self.state == "working" and self.mon and self.mon.get("enabled") and self.mon.get("consent_accepted"))

    # ── workers ────────────────────────────────────────────────────────
    def sampler_loop(self):
        was = False
        while not self.stop.is_set():
            t0 = time.time()
            now_tracking = self.tracking()
            if now_tracking:
                app, title = (None, None)
                if self.mon["settings"].get("track_apps"):
                    app, title = sysinfo.active_window()
                s = self.agg.tick(app, title, sysinfo.os_idle_seconds())
                if s:
                    self.queue.push(s)
            elif was:
                s = self.agg.flush_partial()                  # break or end of shift: keep what we measured
                if s:
                    self.queue.push(s)
            was = now_tracking
            self.stop.wait(max(0.05, 1.0 - (time.time() - t0)))

    def sync_loop(self):
        while not self.stop.is_set():
            try:
                self.apply_state(self.api.post("/api/employee/shift/heartbeat"))
                self.online = True
                if time.time() - self.last_cfg > config.CONFIG_REFRESH_SECONDS:
                    self.refresh_config()
                self.upload_samples()
                self.maybe_screenshot()
            except ApiError as e:
                self.online = e.status != 0
                if e.status == 403 and e.detail == "password_change_required":
                    self.shutdown()
            except Exception:
                self.online = False
            self.update_tray()
            self.stop.wait(config.UPLOAD_EVERY_SECONDS)

    def upload_samples(self):
        while len(self.queue) and not self.stop.is_set():
            batch = self.queue.peek(60)
            try:
                self.api.post("/api/employee/monitoring/activity", {"source": "agent", "samples": batch})
                self.queue.ack(len(batch))
            except ApiError as e:
                if e.status in (400, 403, 409, 422):           # the server will never accept these: drop them
                    self.queue.ack(len(batch))
                    if e.detail == "consent_required" and self.mon:
                        self.mon["consent_accepted"] = False
                raise

    def maybe_screenshot(self):
        s = (self.mon or {}).get("settings", {})
        if not (self.tracking() and s.get("screenshots_enabled")):
            return
        if time.time() - self.last_shot < s.get("screenshot_interval_minutes", 10) * 60:
            return
        self.last_shot = time.time()
        jpg = sysinfo.capture_screenshot(blur=s.get("blur_screenshots", True))
        if jpg:
            app, _ = sysinfo.active_window()
            self.api.upload("/api/employee/monitoring/screenshot", {"file": ("shot.jpg", io.BytesIO(jpg), "image/jpeg")}, {"app_name": app or ""})

    def start_input_listeners(self):
        """Counts only. The callbacks never look at which key was pressed."""
        try:
            from pynput import keyboard, mouse
            keyboard.Listener(on_press=lambda _k: self.agg.on_key()).start()
            mouse.Listener(on_move=lambda *_: self.agg.on_move(),
                           on_click=lambda x, y, b, pressed: pressed and self.agg.on_click(),
                           on_scroll=lambda *_: self.agg.on_scroll()).start()
        except Exception:
            pass              # without the OS permission we still measure idle time through the OS

    # ── shift actions (tray menu) ──────────────────────────────────────
    def shift(self, action: str):
        try:
            self.apply_state(self.api.post(f"/api/employee/shift/{action}"))
        except ApiError as e:
            self.notify(e.detail)

    def notify(self, msg: str):
        try:
            if self.icon:
                self.icon.notify(msg, "HRPro")
        except Exception:
            pass

    # ── tray ───────────────────────────────────────────────────────────
    def status_text(self) -> str:
        if not self.online:
            return "Offline: will upload later"
        label = {"working": "Working", "on_break": "On break", "ended": "Shift ended", "not_started": "Shift not started"}.get(self.state, self.state)
        if self.state == "working" and not self.tracking():
            return "Working (activity tracking off)"
        return label + (" · tracking" if self.tracking() else "")

    def update_tray(self):
        if not self.icon:
            return
        color = "#dc2626" if not self.online else {"working": "#16a34a", "on_break": "#f59e0b"}.get(self.state, "#94a3b8")
        if color != self._color:
            self._color, self.icon.icon = color, tray_image(color)
        self.icon.title = f"HRPro · {self.status_text()}"
        try:
            self.icon.update_menu()
        except Exception:
            pass

    def run_tray(self):
        import pystray
        M, I = pystray.Menu, pystray.MenuItem
        menu = M(
            I(lambda _i: self.status_text(), None, enabled=False),
            I("Start shift", lambda *_: self.shift("start"), visible=lambda _i: self.state in ("not_started", "ended")),
            I("Take a break", lambda *_: self.shift("break"), visible=lambda _i: self.state == "working"),
            I("Resume work", lambda *_: self.shift("resume"), visible=lambda _i: self.state == "on_break"),
            I("End shift", lambda *_: self.shift("end"), visible=lambda _i: self.state in ("working", "on_break")),
            M.SEPARATOR,
            I("Open web portal", lambda *_: webbrowser.open(config.PORTAL_URL or config.SERVER_URL), visible=lambda _i: True),
            I("Start with my computer", lambda *_: autostart.set_enabled(not autostart.is_enabled()), checked=lambda _i: autostart.is_enabled()),
            I("Sign out", lambda *_: self.sign_out()),
            I("Quit", lambda *_: self.shutdown()),
        )
        self.icon = pystray.Icon(config.APP_NAME, tray_image("#94a3b8"), "HRPro", menu)
        self.icon.run(setup=self._after_tray_ready)

    def _after_tray_ready(self, icon):
        icon.visible = True
        threading.Thread(target=self.sampler_loop, daemon=True).start()
        threading.Thread(target=self.sync_loop, daemon=True).start()
        self.notify("HRPro is running. Activity is only tracked while your shift is running.")

    def sign_out(self):
        if self.local.get("email"):
            forget_password(self.local["email"])
        config.save_local({"email": ""})
        self.shutdown()

    def shutdown(self):
        self.stop.set()
        if self.icon:
            self.icon.stop()

    # ── main ───────────────────────────────────────────────────────────
    def main(self):
        if not self.sign_in():
            return
        try:
            self.refresh_config()
            if sys.platform == "darwin" and not self.local.get("mac_permissions_shown"):
                info_dialog("HRPro: permissions", "macOS will ask for permission to monitor input (Accessibility / Input Monitoring) and, "
                            "if screenshots are on, Screen Recording. Please allow them in System Settings → Privacy & Security, then restart the app.")
                config.save_local({"mac_permissions_shown": True})
            self.ensure_consent()
            st = self.api.get("/api/employee/shift/today")
            self.apply_state(st)
            if config.AUTO_START_SHIFT and st.get("state") == "not_started":
                self.apply_state(self.api.post("/api/employee/shift/start"))
        except ApiError as e:
            info_dialog("HRPro", f"Could not start: {e.detail}")
            return
        self.start_input_listeners()
        self.run_tray()


if __name__ == "__main__":
    lock = single_instance()
    if lock is None:
        sys.exit(0)                       # already running
    Agent().main()
