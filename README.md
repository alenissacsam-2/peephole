<p align="center">
  <img src="docs/media/poster.jpg" alt="Peephole: your laptop, watched while you're away" width="520">
</p>

<h1 align="center">Peephole</h1>

<p align="center">
  A free Windows tray app that watches your laptop while you're away and alerts your phone on Telegram.<br>
  <a href="https://github.com/alenissacsam-2/peephole/releases/latest"><b>Download the installer</b></a> · MIT licensed · Windows 10 and 11
</p>

---

Arm Peephole when you step away. If someone types, moves the mouse, moves in front of the camera or unplugs the charger, it takes photos and a short audio clip and sends them to your phone through your own Telegram bot. It can also put a warning on the screen, say it out loud, or lock Windows.

Everything is stored and processed on the laptop. Nothing leaves it except messages to your own Telegram chat. There are no paid services, no accounts and no cloud storage.

## What it does

- **Alerts your phone.** Photos, an audio clip and a short description of what happened arrive in your Telegram chat within seconds.
- **Warns the person at the laptop.** In deter mode a full-screen warning appears and is spoken aloud. In lockdown mode Windows locks after the first photo.
- **Recognises you.** Each photo is tagged owner, unknown or no face, on the device. The warning closes when it sees your face, and you are still told.
- **Lets you look in.** Send `/live` and the bot replies with a secret link to a live camera view. Send `/snap`, `/listen`, `/warn` or `/lock` for the rest.
- **Keeps going.** It runs with the display off, restarts failed parts on its own, queues messages while offline, and re-arms after a reboot.
- **Keeps secrets out of files.** The bot token and chat id live in Windows Credential Manager, never in config or logs.

## Screenshots

<p align="center">
  <img src="docs/media/dashboard-full.png" alt="Dashboard while armed, with response mode, sensors, timing and recent incidents" width="300">
  &nbsp;&nbsp;
  <img src="docs/media/overlay.png" alt="Full-screen warning: This laptop is protected. The owner has been alerted and is watching." width="460">
</p>
<p align="center">
  <img src="docs/media/wizard-telegram.png" alt="Setup step: connect your Telegram bot" width="380">
  &nbsp;&nbsp;
  <img src="docs/media/tray_menu.png" alt="Tray menu with Armed toggle and response modes" width="210">
</p>

## Install

1. Download `Peephole-Setup-x.y.z.exe` from the [latest release](https://github.com/alenissacsam-2/peephole/releases/latest) and run it. No admin rights are needed.
2. The installer is unsigned, so Windows SmartScreen shows "Windows protected your PC". Choose More info, then Run anyway.
3. Leave "Launch Peephole" ticked. The first run opens setup: a PIN, your Telegram bot, and a few photos of your face.

cloudflared is bundled, so `/live` video works without a separate download.

## Run from source

You need Windows 10 or 11, Python 3.12 and uv.

1. Open a terminal in the project folder and run `uv sync`.
2. Run `uv run python -m peephole`.
3. The first run opens setup.

## Build the installer

Run `powershell -File packaging\build.ps1`. It needs Inno Setup 6 and writes `dist\Peephole-Setup-<version>.exe`.

## Set up Telegram

1. Open @BotFather in Telegram, send `/newbot`, and choose a name.
2. Copy the bot token that BotFather gives you.
3. In setup, paste the token into the Telegram step and press Check. It should show "Found @name".
4. Send `/start` to your bot in Telegram. Setup shows "Found chat" with your name.
5. Press "Use this chat". Your phone receives "Peephole is connected."

The token and chat id are kept in Windows Credential Manager under the service name "Peephole". They are never written to a file.

## Reference photos

Setup asks for 5 to 10 photos of your face, 8 by default. Peephole keeps only frames with exactly one face. It trains a face model on them and sends the photos to your Telegram chat.

Each incident photo is tagged "owner", "unknown" or "no face". An alert is never suppressed because the face is tagged as the owner. The tag only affects the warning screen: in deter mode it isn't shown if the first photo is tagged "owner", and while it is up, Peephole checks the camera every 2 seconds and closes it when it recognises your face. Your phone is told when that happens. Peephole stays armed.

## Using it

The tray icon shows the state. Disarmed is an ink ring. Arming is a dashed cobalt ring. Armed is a solid cobalt disc. Alert is an orange disc. The tooltip reads "Peephole — Guarding (Deter)" with the current mode.

To arm, press Arm on the dashboard plate or choose "Armed" in the tray. The plate counts down the arm delay, 30 seconds by default. Step away during the countdown. Triggers during the countdown are ignored. Press Cancel to stop.

Choose one of three response modes on the dashboard, or from the tray under "Response":

- Silent: "Takes photos and alerts your phone. Nothing on screen."
- Deter: "Also shows a warning and speaks it aloud." This is the default.
- Lockdown: "Also locks Windows right after the first photo."

Closing the dashboard hides it to the tray. Peephole keeps running there.

A PIN is needed to disarm, to quit, or to change settings while armed. Disarming from the tray asks for the PIN too. Setup asks you to choose a PIN of 4 to 12 digits. After 5 wrong PINs, the PIN prompt locks for 60 seconds. Every wrong PIN entered while armed counts as a trigger.

## Phone commands

Send these to your bot, or type `/` in the chat to pick one from the menu. Commands are not case-sensitive.

| Command | What it does |
|---|---|
| `/status` | Shows the current state, mode, sensors, battery, last incident and queued messages. |
| `/arm` | Starts guarding now, with no countdown. |
| `/disarm` | Stops guarding. |
| `/mode silent\|deter\|lockdown` | Sets the response mode. |
| `/snap` | Takes a photo from the camera and sends it. |
| `/live [min]` | Live camera video. If [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/) is available (the installer bundles it), the bot sends a secret link to a free Cloudflare quick tunnel; open it in your phone's browser. Without cloudflared (or if the tunnel fails) it falls back to one photo in the chat that refreshes every 3 seconds. Minutes from 1 to 10, default 5. `/live stop` ends it. Frames are not saved. |
| `/listen [s]` | Records an audio clip, raises its volume and sends it. Seconds from 1 to 60, default 10. |
| `/warn [text]` | Shows the warning screen and speaks it, with the text you give or the default warning. |
| `/say text` | Speaks the text on the laptop. |
| `/lock` | Locks the laptop. |
| `/log [n]` | Lists the most recent incidents. Count from 1 to 10, default 5. |
| `/help` | Lists the commands. `/start` shows the same list. |

Commands from other chats are ignored. Commands sent more than a minute before Peephole started are ignored.

## Settings

The dashboard saves each change at once. The table below lists every field in `config.json`. Where the dashboard shows the setting, its label is given. Otherwise the field name is shown.

| Field | Dashboard label | Default | Range or values | Meaning |
|---|---|---|---|---|
| `mode` | Response | deter | silent, deter, lockdown | How Peephole responds to a trigger. |
| `arm_delay_s` | Arm delay | 30 | 0–600 s | Countdown before guarding starts after arming. |
| `cooldown_s` | Cooldown | 60 | 10–3600 s | Triggers closer together than this join the same incident. |
| `max_incidents_per_hour` | (none) | 6 | 1–60 | New incidents allowed per hour. Extra triggers are counted and reported later. |
| `photos_per_incident` | Photos per incident | 3 | 1–10 | Photos taken for each incident. |
| `photo_interval_s` | (none) | 1.0 | 0.2–10 s | Time between incident photos. |
| `audio_seconds` | Audio clip | 10 | 0–60 s, 0 = off | Length of the audio clip per incident. |
| `camera_watch` | Camera watch | on | on, off | Watch the camera for movement. |
| `camera_index` | (none) | 0 | 0–9 | Which camera to use. |
| `camera_fps` | (none) | 2.0 | 0.5–10 | How often the camera is checked for movement. |
| `motion_sensitivity` | Motion sensitivity | 5 | 1–10 | Higher reacts to smaller movement. |
| `input_watch` | Keyboard and mouse | on | on, off | Trigger on keyboard or mouse use. |
| `power_watch` | Charger unplugged | on | on, off | Trigger when the charger is unplugged. |
| `warning_text` | Warning | "This laptop is protected. The owner has been alerted and is watching." | 1–200 characters | Text on the warning screen and in speech. |
| `speak_warning` | (none) | on | on, off | Speak the warning aloud in deter mode. |
| `overlay_seconds` | (none) | 120 | 10–3600 s | How long the warning screen stays up. |
| `heartbeat_hours` | (none) | 24 | 0–168 h, 0 = off | Send a status message at this interval while armed. |
| `retention_days` | (none) | 30 | 1–365 days | Delete captures older than this. |
| `start_with_windows` | Start with Windows | off | on, off | Start Peephole at sign-in in the tray. |
| `pin_hash` | (none) | empty | set by setup | Hash of your PIN. |
| `setup_done` | (none) | off | set by setup | Whether setup has finished. |

## Leaving it for days

These Windows settings matter when you leave the laptop for a long time.

1. Open Settings, then Power & battery, then Screen and sleep. Set "sleep" to Never when plugged in. The screen may turn off and Peephole keeps working, because it holds the system awake while armed.
2. If you will leave the lid closed, open Control Panel, then Power Options, then "Choose what closing the lid does". Set it to Do nothing when plugged in.
3. Turn on "Start with Windows" in the dashboard footer. After a reboot, Peephole starts in the tray. If it was armed, it re-arms and sends "Peephole restarted and is still armed".
4. The heartbeat message is sent every `heartbeat_hours` while armed. The default is 24 hours.

## Where things are

Peephole keeps its files in `%LOCALAPPDATA%\Peephole`. If the environment variable `PEEPHOLE_HOME` is set, that folder is used instead.

- `config.json` holds the settings. It contains no secrets.
- `peephole.db` is the SQLite database of incidents and queued messages.
- `logs\peephole.log` is the log. It rotates at 1 MB and keeps 5 old files.
- `captures\YYYY-MM-DD\` holds incident photos and audio, one folder per day.
- `snaps\` holds photos and clips from `/snap` and `/listen`.
- `refs\` holds your reference photos and the trained face model.

Captures older than `retention_days` are deleted. The logs never contain the Telegram token.

## Check your setup

Run this from the project folder:

```
uv run python -m peephole --selfcheck
```

The installed app has no console, so `Peephole.exe --selfcheck` writes the same report to `selfcheck.txt` in the data folder.

It prints one line per item:

1. `camera`: ok if the camera opens and returns a frame. FAIL means the camera cannot be opened or read.
2. `microphone`: ok if an input device is found. "none found" means audio clips will be skipped.
3. `keyring`: ok if the Telegram credentials can be read from Windows Credential Manager. FAIL means they cannot.
4. `telegram`: ok with the bot name if the token works. "not configured" means setup is not done. FAIL shows the error.
5. `autostart`: on or off, for Start with Windows.
6. `power`: AC or battery, and the battery percentage.
7. `face model`: how many reference photos exist, and whether the trained model file is present.
8. `settings`: the path of `config.json`.

The command exits with 1 if Telegram is not working, including when it is not configured. Otherwise it exits with 0.

## Limits

Be aware of these limits.

- Someone who knows to end the process in Task Manager, shut the laptop down, or pull the battery can stop Peephole. A shutdown is reported only if Windows shuts down gracefully. Lockdown mode is the strongest response, but it does not stop a determined attacker from killing the process.
- Closing the lid or letting the laptop sleep stops Peephole, unless the power settings above are set.
- The camera LED is on while armed with camera watch.
- Face tagging uses a lightweight LBPH model and can be wrong.
- Alerts need an internet connection. Messages are queued on disk and retried when you are back online.
- WhatsApp is not supported, because it has no free API.

## Development

Run these from the project folder.

1. Install dependencies: `uv sync`
2. Run the app: `uv run python -m peephole`. Add `--minimized` to start in the tray only.
3. Preview the UI: `uv run python -m peephole.ui.preview`
4. Run the tests: `uv run pytest -q`
5. Lint: `uv run ruff check`
6. Check formatting: `uv run ruff format --check`

The design contracts are in `docs/SPEC.md` and `docs/UI.md`. The project map is in `filemap.md`.

## License

MIT. See [LICENSE](LICENSE).
