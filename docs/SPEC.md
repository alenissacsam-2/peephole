# Peephole — spec

Windows anti-theft utility. Owner arms it and leaves (a day up to a 10-day trip). It watches for someone at the laptop, captures timestamped photos plus audio, responds locally (warning, lock) and alerts the owner's phone via Telegram. The owner controls it from Telegram.

## Goals (MVP)
1. Setup wizard: PIN, Telegram bot connect, optional Google Drive, 5–10 reference face photos (sent to Telegram and Drive).
2. Arm/disarm from dashboard, tray, Telegram. Local disarm/quit while armed needs the PIN.
3. Triggers while armed: keyboard/mouse input, camera motion (low fps), charger unplugged, wrong PIN.
4. Incident = timestamped, stamped photos + audio clip + reason log, deduplicated by cooldown, capped per hour.
5. Response modes: `silent` (capture + alert), `deter` (+ full-screen warning + spoken warning, default), `lockdown` (+ spoken warning + Windows lock after the first photo).
6. Telegram commands: /status /arm /disarm /mode /snap /live /listen /warn /say /lock /log /help.
7. Survives: display off, no network (persistent outbox), no camera/mic (degrades), crashes in a thread (supervised restart), reboot (re-arms if it was armed, with autostart on).
8. Low CPU: no per-frame ML. Motion = 160×120 grayscale diff at ~2 fps. Faces only on captured photos.

## Non-goals
WhatsApp (no free API). Paid APIs. Any server we host. Video recording. Auto-disarm by face (owner match only tags captures). Preventing a determined attacker from killing the process (lockdown mode is the strong option; documented).

## Stack
Python 3.12 (uv-managed venv), PySide6 ≥6.7, opencv-contrib-python-headless ≥4.9 (headless: the non-headless wheel bundles Qt and clashes with PySide6; contrib for `cv2.face` LBPH), numpy, sounddevice, pywin32 (SAPI speech), keyring (Windows Credential Manager), requests, google-auth + google-auth-oauthlib. Dev: pytest, ruff. Windows 10/11 only.

## Data on disk
`paths.py`: `HOME = %PEEPHOLE_HOME% or %LOCALAPPDATA%\Peephole`
- `config.json` (non-secret settings), `peephole.db` (SQLite, WAL), `logs/peephole.log` (rotating 1 MB × 5)
- `captures/YYYY-MM-DD/inc<id>-<HHMMSS>-<n>.jpg`, `.wav`; `snaps/` for /snap and /listen
- `refs/ref-<n>.jpg` (reference faces), `refs/lbph.yml` (trained model)
- `drive_client.json` (Google OAuth desktop client file the user picked; copied in)

Secrets live only in keyring, service `Peephole`: `telegram_token`, `telegram_chat_id`, `drive_token` (OAuth creds JSON). Env overrides: `PEEPHOLE_TELEGRAM_TOKEN`, `PEEPHOLE_TELEGRAM_CHAT_ID`. Nothing secret in config.json, logs or the repo. Logs never print the token.

## Settings (`config.py`, dataclass `Settings`)
Load ignores unknown keys, replaces wrong types with defaults, clamps ranges. Save is atomic (tmp + `os.replace`).

| field | default | range |
|---|---|---|
| mode | "deter" | silent/deter/lockdown |
| arm_delay_s | 30 | 0–600 |
| cooldown_s | 60 | 10–3600 |
| max_incidents_per_hour | 6 | 1–60 |
| photos_per_incident | 3 | 1–10 |
| photo_interval_s | 1.0 | 0.2–10 |
| audio_seconds | 10 | 0–60 (0 = off) |
| camera_watch | true | |
| camera_index | 0 | 0–9 |
| camera_fps | 2.0 | 0.5–10 |
| motion_sensitivity | 5 | 1–10 |
| input_watch | true | |
| power_watch | true | |
| warning_text | "This laptop is protected. The owner has been alerted and is watching." | 1–200 chars |
| speak_warning | true | |
| overlay_seconds | 120 | 10–3600 |
| drive_enabled | false | |
| heartbeat_hours | 24 | 0–168 (0 = off) |
| retention_days | 30 | 1–365 |
| start_with_windows | false | |
| pin_hash | "" | `scrypt$<salt hex>$<hash hex>` |
| setup_done | false | |

Persistent runtime state (armed flag, Telegram update offset) lives in the SQLite `kv` table, not config.

## Module contracts
Every module below is owned by one task. Signatures are the contract; workers may add private helpers, not change these.

### `peephole/paths.py`
`home() -> Path` (creates dirs), `config_path()`, `db_path()`, `log_dir()`, `captures_dir(day: date)`, `snaps_dir()`, `refs_dir()`, `drive_client_path()`.

### `peephole/config.py`
`Settings` dataclass (fields above), `load() -> Settings`, `save(s: Settings) -> None`, `Mode` values as plain strings.

### `peephole/secretstore.py`
`get(name) -> str | None` (env override first, then keyring; keyring errors → None + log), `set(name, value)`, `delete(name)`.

### `peephole/pin.py`
`hash_pin(pin: str) -> str`, `verify_pin(pin: str, stored: str) -> bool` (scrypt n=2**14 r=8 p=1, 16-byte salt, `hmac.compare_digest`). `valid_pin(pin) -> bool` = 4–12 digits.

### `peephole/core/supervise.py`
`supervise(name: str, fn: Callable[[threading.Event], None], stop: threading.Event) -> threading.Thread`: daemon thread; if `fn` raises, log the exception, back off 1→2→4…30 s, call it again; returns when `stop` is set. Also `install_excepthooks()` (sys + threading → log).

### `peephole/core/store.py` — `Store(db_path)`
Thread-safe (one connection, `check_same_thread=False`, a lock, WAL).
- incidents: `create_incident(started_at: datetime, mode: str, reason: str) -> int`, `update_incident(id, **fields)` (fields: ended_at, reasons list, face, photos list[str], audio str|None, merged int, actions list[str]), `get_incident(id)`, `recent_incidents(n) -> list[dict]`, `count_since(dt) -> int`, `purge_before(dt) -> list[str]` (returns file paths of deleted rows so the caller deletes files).
- outbox: `outbox_add(channel: str, kind: str, payload: dict) -> int`, `outbox_due(now: float, limit=10) -> list[dict]`, `outbox_done(id)`, `outbox_retry(id, next_try_at: float, error: str)`, `outbox_pending() -> int`.
- kv: `get(key, default=None) -> str | None`, `set(key, value: str)`.

### `peephole/system/winapi.py` (ctypes only)
`last_input_tick() -> int`, `on_ac_power() -> bool | None`, `battery_percent() -> int | None`, `keep_awake(on: bool)` (SetThreadExecutionState ES_CONTINUOUS|ES_SYSTEM_REQUIRED; per-thread, call from a long-lived thread), `lock_workstation() -> bool`, `single_instance(name="Local\\PeepholeSingleton") -> object | None` (mutex handle or None if already running), `set_autostart(enabled: bool, command: str)`, `autostart_enabled() -> bool` (HKCU `...\CurrentVersion\Run`, value `Peephole`).

### `peephole/sensors/`
- `camera.py`: `Camera(index)` with `open() -> bool` (CAP_DSHOW, 640×480, discard 5 warm-up frames), `close()`, `is_open`, `frame() -> np.ndarray | None` (BGR), all guarded by one lock so motion watch and capture share it. `MotionDetector(sensitivity)`: `feed(gray160x120) -> bool` (running-average background α=0.1, blur 5, absdiff threshold 25; changed-pixel ratio above `0.10 * 0.7**(s-1)` on 2 consecutive frames → True; ratio > 0.6 = lighting change → reset background, return False; first 6 frames only learn), `reset()`. `CameraWatch(camera, fps, sensitivity, on_motion: Callable[[str], None])`, `run(stop)`: opens camera, loops at `fps`, calls `on_motion("motion near the laptop")`; on read failure close + retry every 10 s; releases the camera when stopped.
- `input_watch.py`: `InputWatch(on_input: Callable[[str], None], interval=0.5)`, `run(stop)`: baseline tick at start; any change → `on_input("keyboard or mouse used")`, then re-baseline.
- `power_watch.py`: `PowerWatch(on_unplug: Callable[[str], None], interval=2.0)`, `run(stop)`: AC True→False → `on_unplug("charger unplugged")`.

### `peephole/media/`
- `faces.py`: `detect(bgr) -> list[tuple[int,int,int,int]]` (Haar frontalface_default from `cv2.data.haarcascades`), `FaceBook(refs_dir)`: `train() -> int` (reads `ref-*.jpg`, largest face per image, 200×200 gray, LBPH, saves `lbph.yml`; returns faces used), `load() -> bool`, `tag(bgr) -> str` returns `"owner"`, `"unknown"`, or `"no face"` (LBPH distance < 70 → owner; untrained → "unknown" if a face is found).
- `audio.py`: `record(seconds: float, path: Path) -> Path | None` (sounddevice, 16 kHz mono int16, stdlib `wave`; any device error → None + log).
- `speech.py`: `speak(text: str)` (SAPI via `win32com.client.Dispatch("SAPI.SpVoice")`, `pythoncom.CoInitialize` per call thread, volume 100; errors logged, never raised), `chime()` (winsound, async).
- `stamp.py`: `stamp(bgr, lines: list[str]) -> np.ndarray` — adds a dark bar under the image (does not cover the face) with up to 3 lines of white text; returns a new image.

### `peephole/core/events.py`
```python
class State(StrEnum): DISARMED="disarmed"; ARMING="arming"; ARMED="armed"
@dataclass(frozen=True) class Trigger: kind: str  # input|motion|power|pin|test|manual
                                      detail: str; at: datetime  # local, tz-aware
@dataclass class Status: state: State; mode: str; armed_since: datetime|None; arming_left_s: int|None
    active_incident: int|None; sensors: dict[str, str]  # camera|input|power|mic|telegram|drive -> "ok"|"off"|"error: …"
    last_incident: dict|None; incidents_today: int; outbox_pending: int
    on_ac: bool|None; battery: int|None
```

### `peephole/core/incidents.py` — `IncidentTracker(cooldown_s, max_per_hour)` (pure, monotonic clock passed in)
`feed(now: float) -> Decision` with `Decision = "new" | "merge" | "suppressed"`:
no open incident, or `now - last_trigger > cooldown` → `"new"` if fewer than `max_per_hour` new incidents in the last 3600 s, else `"suppressed"`. Otherwise `"merge"` and the window extends. `close_due(now) -> bool` true once when the open incident's cooldown has elapsed (caller sends the summary). `merged` count readable. `reset()`.

### `peephole/core/engine.py` — `Guard`
```python
Guard(settings: Settings, store: Store, outbox: Outbox, ui: UiHooks | None, camera: Camera | None = None, faces: FaceBook | None = None)  # camera/faces injectable for tests
UiHooks protocol: show_warning(text: str, sub: str) -> None; hide_warning() -> None  # called from worker threads
start(); stop()
arm(source: str, immediate: bool = False) -> str      # refuses if setup not done; ARMING for arm_delay_s unless immediate
disarm(source: str) -> str
set_mode(mode: str, source: str) -> str
status() -> Status
trigger(t: Trigger) -> None                            # ignored unless ARMED
test_alert() -> str                                    # runs a full incident with kind "test", any state
snap(source) -> str; live(seconds: int, source) -> str (0 stops; MJPEG video through a cloudflared quick tunnel when `stream.find_cloudflared()` finds it, else, or if the tunnel fails, one photo edited every LIVE_FRAME_S; frames not kept); listen(seconds: int, source) -> str
warn(text: str | None, source) -> str; say(text: str, source) -> str; lock(source) -> str
recent_incidents(n: int) -> list[dict]
apply_settings(s: Settings) -> None                    # restarts sensors whose settings changed
subscribe(cb: Callable[[str, object], None])           # events: "state" (Status), "incident" (dict), "health" (Status)
report_health(name: str, value: str) -> None          # app reports "telegram"/"drive" health; merged into Status.sensors
reload_faces() -> None                                 # wizard calls it after FaceBook.train()
```
All public methods are thread-safe and return a short human sentence (used as the Telegram reply). Remote `arm` is immediate.

Incident pipeline (one capture worker thread, queue):
1. Start audio recording thread (if `audio_seconds` > 0).
2. Photo 1 → face tag → stamp (`PEEPHOLE · 2026-12-09 11:02:37 · #12`, `keyboard or mouse used · DETER`, `face: unknown`) → save → outbox: photo + caption **immediately**.
3. Respond by mode. deter: `ui.show_warning(warning_text, "Photo and audio recorded · HH:MM:SS")`, `chime()`, `speak(warning_text)` if speak_warning. lockdown: speak, then `lock_workstation()`. silent: nothing. Skip responses if disarmed meanwhile.
4. Remaining photos every `photo_interval_s` → outbox media group; wait for audio → outbox file; drive copies of every file if enabled.
5. Store incident row (reasons, face = best tag across photos with owner < unknown < no face priority "unknown" wins, actions e.g. `["alerted","warned","spoke","locked"]`).
Merged triggers append reasons to the open incident; no new capture. When `close_due`, send one summary if merged > 0 ("Incident #12 ended: 7 more triggers in 3 min"). Suppressed → counted, mentioned in the next summary/heartbeat.

Owned threads (via `supervise`): engine tick (1 s: arming countdown, incident close, overlay timeout, heartbeat, daily retention purge, owns `keep_awake`), capture worker, sensors (only while ARMED; camera released when disarmed so the LED goes off).
Startup: if kv `armed == "1"` → arm immediately and send "Peephole restarted and is still armed (mode …)".

### `peephole/remote/`
- `telegram.py`: `TelegramError(Exception, retryable: bool)`. `TelegramClient(token, chat_id, session=None)`: `get_me()`, `send_message(text)`, `send_photo(path, caption)`, `send_media_group(paths, caption)` (≤10; caption on first), `send_document(path, caption)`, `get_updates(offset, timeout=25)`, `set_commands(commands)`, `edit_photo(message_id, path, caption)`; `send_photo` returns the sent message. 429/5xx/network → retryable; 400/401/403 → not. `TelegramPoller(client, store, handle: Callable[[str], str | None], started_at: float, menu=None)`, `run(stop)`: sets the "/" command menu once, then long-poll, persist offset in kv `tg_offset`, only messages from `chat_id`, drop messages older than `started_at - 60`, reply with `handle`'s return. `discover_chat(token, timeout_s=120, stop=None) -> tuple[str, str] | None` returns (chat_id, display name) of the first /start (wizard).
- `drive.py`: `DriveUploader(client_path, token_json: str | None)`: `connect_interactive() -> str` (InstalledAppFlow, scope `drive.file`, `run_local_server(port=0)`, returns creds JSON for keyring), `upload(path) -> str` (multipart upload into folder "Peephole", created once and its id cached in kv `drive_folder`), refreshes tokens and returns updated creds JSON via `token_json` attribute.
- `outbox.py`: `Outbox(store, telegram: TelegramClient | None, drive: DriveUploader | None)`: `message(text)`, `photos(paths, caption)`, `file(path, caption)`, `drive(path)` (no-op without drive), `live_photo(path, caption, message_id) -> int` (sent now, not queued), `pending()`, `run(stop)` (drains due rows; backoff 5 s ×2 up to 10 min; non-retryable or missing file → drop with log), `flush(timeout_s)`, `set_clients(telegram, drive)`.
- `stream.py`: `find_cloudflared() -> str | None`; `LiveVideo(grab, cloudflared)`: `serve_local() -> port` (127.0.0.1 only, pages under a random secret path, max 3 viewers), `start(timeout_s=45) -> url` (raises if no tunnel; returns only once the new hostname resolves via Cloudflare DoH, up to 90 s, see `wait_until_resolvable(host)`), `stop()`. cloudflared is tied to Peephole with a kill-on-close job object.
- `commands.py`: `handle(guard, text: str) -> str`. Commands (case-insensitive, `@botname` suffix allowed): `/help` `/start` `/status` `/arm` `/disarm` `/mode silent|deter|lockdown` `/snap` `/live [min≤10, default 5]|stop` `/listen [s≤60, default 10]` `/warn [text]` `/say text` `/lock` `/log [n≤10, default 5]`. Unknown → short help hint. `/status` formats `Status` into ~8 lines (state, mode, since, sensors, battery/AC, last incident, queued messages).

### `peephole/ui/` — see `docs/UI.md` for the visual spec
`theme.py` (tokens + QSS), `icons.py` (QPainter-drawn app/tray icons per state, pill indicator pixmaps), `widgets.py` (Toggle, Segmented, Plate, Stamp, Section), `overlay.py` (WarningOverlay; implements UiHooks via signals), `pin_dialog.py` (`ask_pin(parent, settings, guard) -> bool`; every wrong PIN while armed → `guard.trigger(Trigger("pin", "wrong PIN entered", now))`; 5 wrong → 60 s lockout), `tray.py`, `dashboard.py`, `wizard.py`.

### `peephole/app.py` + `__main__.py`
`python -m peephole` (GUI, `pythonw` for no console), `--selfcheck` (prints camera/mic/keyring/Telegram/Drive/autostart report, exits non-zero on hard failures), `--minimized`. Single-instance, logging, excepthooks, wires Store→Outbox→Guard→UI, Telegram poller, shutdown message when armed.

## Key flows
- First run → wizard → dashboard. Later runs start in tray (`--minimized` via autostart).
- Arm locally → ARMING countdown on the plate → ARMED. Someone types → photo 1 to phone in ~2 s, warning on screen + voice, more photos + 10 s audio follow.
- Phone: `/status`, `/warn Put it down`, `/lock`, `/disarm`.

## Edge cases (must hold)
Camera busy/missing → sensors["camera"]="error…", input/power still guard, retry every 10 s. No mic → photos only. Offline → outbox persists and drains later. Bad token → status shows it, no crash. Disarm mid-incident → capture finishes, no warning/lock. Triggers during ARMING ignored. Clock jumps → only monotonic time for cooldowns. Sleep/resume → keep_awake prevents sleep while armed; lid close needs power settings (README). Disk full → logged, incident row still saved, alert text still sent. Display off → nothing depends on the display. Stale Telegram commands from before startup ignored. Other chats ignored silently. Two instances → second exits with a message.

## Definition of done
`uv run pytest` green, `uv run ruff check` clean, `uv run python -m peephole --selfcheck` runs, the app starts, wizard completes against a real bot, a test alert reaches the phone with photo + audio, all three modes behave, commands work, CPU while armed stays low (target < 5 % on a typical laptop).
