# Peephole â€” build plan

Contract: `docs/SPEC.md` (modules and signatures), `docs/UI.md` (visual spec). Status: [ ] open, [x] accepted.

| # | Task | Tier / model | After |
|---|---|---|---|
| 1 | Scaffold | light / haiku | â€” |
| 2 | Foundations | medium / sonnet | 1 |
| 3 | Sensors and media | medium / sonnet | 1 |
| 4 | Remote (Telegram, Drive, outbox, commands) | medium / sonnet | 1 |
| 5 | Engine | careful / opus | 2, 3, 4 |
| 6 | UI kit, overlay, tray, PIN dialog | medium / sonnet | 1 |
| 7 | Dashboard and wizard | medium / sonnet | 6 |
| 8 | App wiring and self-check | medium / sonnet | 5, 7 |
| 9 | README and setup guide | light / haiku | 8 |

## [x] 1 Scaffold
`pyproject.toml` for uv (Python 3.12 pinned with `.python-version`, deps from SPEC "Stack", dev group pytest + ruff, ruff line length 110), package tree exactly as `filemap.md` with each module containing only a docstring, `peephole/paths.py` implemented, `tests/` with `conftest.py` that points `PEEPHOLE_HOME` at a tmp dir. Verify: `uv sync`, `uv run python -c "import cv2, cv2.face, PySide6, sounddevice, keyring, win32com.client, google_auth_oauthlib"`, `uv run pytest` (0 tests OK), `uv run ruff check`.

## [x] 2 Foundations
`config.py`, `secretstore.py`, `pin.py`, `core/supervise.py`, `core/store.py`, `system/winapi.py` per SPEC. Tests: config clamping/bad JSON/unknown keys/atomic save; pin hash/verify/valid; store incidents + outbox + kv + purge; supervise restarts a crashing fn and stops on event; winapi smoke (calls return the right types).

## [x] 3 Sensors and media
`sensors/camera.py`, `sensors/input_watch.py`, `sensors/power_watch.py`, `media/faces.py`, `media/audio.py`, `media/speech.py`, `media/stamp.py`. Tests: MotionDetector on synthetic frames (static â†’ False, moving block â†’ True, global brightness jump â†’ False), stamp keeps the original pixels and adds the bar, faces `tag` returns "no face" on a blank image, InputWatch/PowerWatch fire callbacks with monkeypatched winapi.

## [x] 4 Remote
`remote/telegram.py`, `remote/drive.py`, `remote/outbox.py`, `remote/commands.py`. Tests with fake HTTP session and a fake Guard: retryable vs fatal errors, chat filtering, stale message drop, offset persistence, outbox backoff/drop/missing-file, every command's parsing and reply.

## [x] 5 Engine
`core/events.py`, `core/incidents.py`, `core/engine.py` per SPEC. Tests: IncidentTracker (new/merge/suppressed/close_due), Guard with fakes for camera/faces/audio/speech/winapi/outbox: arm delay, trigger ignored while ARMING/DISARMED, incident pipeline order (first photo queued before response), per-mode actions, disarm mid-incident skips responses, merge summary, restart re-arm from kv, apply_settings.

## [x] 6 UI kit
`ui/theme.py`, `ui/icons.py`, `ui/widgets.py`, `ui/overlay.py`, `ui/pin_dialog.py`, `ui/tray.py` per UI.md. Code against the Guard interface in SPEC (use a stub for previews). Provide `python -m peephole.ui.preview` that shows each widget, every plate state and the overlay with a stub guard, so the result can be screenshotted.

## [x] 7 Dashboard and wizard
`ui/dashboard.py`, `ui/wizard.py` per UI.md, using the task 6 widgets. Extend the preview with both.

## [x] 8 App wiring
`app.py`, `__main__.py`: CLI flags, single instance, logging (rotating, token redaction), excepthooks, wiring, poller, autostart toggle, shutdown/quit message, `--selfcheck`. Verify the app starts, the tray appears, `--selfcheck` prints a report.

## [x] 9 README
Install, the BotFather walk-through, Drive OAuth client creation (desktop app, `drive.file`), Windows power settings for the lid and sleep, autostart, the command list, what's stored where, limits (killing the process, lid close).
