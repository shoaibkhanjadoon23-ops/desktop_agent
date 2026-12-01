# HRPro Desktop Agent (Windows + macOS)

Runs in the system tray. After the employee signs in and accepts the tracking notice, it:

* starts / syncs the **shift timer** (same one as the web portal; breaks and "End shift" work from the tray menu)
* during a running shift only, records **counts** of key presses, clicks, scrolls and mouse movements, active vs idle time,
  and the front application. **It never records which keys are pressed**, and never reads passwords, messages or files
* optionally takes **screenshots** (off by default; HR switches them on, can blur them, and the employee can see them)
* pauses on breaks, stops when the shift ends, keeps working offline and uploads later
* shows a tray icon the whole time it runs (green = working, amber = break, grey = idle, red = offline)

## For employees
1. Install, open **HRProAgent**, sign in with your work email. First time: your password is your employee ID,
   and the app asks you to set your own password in the web portal first.
2. Read and accept the notice. You can review your own data, and who looked at it, in the web portal under **My activity**.
3. Optional: tray icon → *Start with my computer*.

### macOS permissions
macOS asks for permission the first time. Open **System Settings → Privacy & Security** and allow HRProAgent under
**Accessibility** and **Input Monitoring** (keyboard / mouse counts), and **Screen Recording** only if HR enabled
screenshots or you want window titles. Restart the app after allowing. Without them the app still measures
active/idle time, just with less detail.

## For you (building the installers)
Installers must be built on the matching OS (Windows `.exe` on Windows, macOS `.dmg` on a Mac).

**Easiest: GitHub Actions** (free). Put this project in a GitHub repository, set a repository *variable* `HRPRO_SERVER_URL`
to your backend address (Settings → Secrets and variables → Actions → Variables), then Actions → *Build desktop agent* →
Run workflow. Download the two files from the run, or push a tag `agent-v1.0.0` to get a Release with download links.

**By hand:**
```
cd desktop_agent
pip install -r requirements.txt
set HRPRO_SERVER_URL=https://your-backend      (Windows)   |   export HRPRO_SERVER_URL=...   (macOS)
python build.py
```
Output is in `dist/`. Then set two environment variables on your backend so employees see download buttons in their
portal (My activity → Desktop app): `AGENT_DOWNLOAD_WINDOWS` and `AGENT_DOWNLOAD_MAC` (links to the files).

### Warnings employees may see
* **Windows SmartScreen** ("unrecognized app") for an unsigned `.exe`: *More info → Run anyway*. A code-signing certificate removes it.
* **macOS Gatekeeper** for an app not signed/notarized with an Apple Developer account: right-click the app → *Open*.
* Some antivirus tools are cautious about any program that watches input. Counting-only tracking and a visible tray icon help; for a
  company-wide rollout, ask IT to allow-list the app.

## Tests
`python tests/test_core.py` and `python tests/test_agent_flow.py`. No display, network or OS permissions needed.
