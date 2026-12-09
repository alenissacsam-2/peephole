# Peephole — UI brief

Mode: Operate. The owner opens the dashboard rarely and must read state at a glance. The intruder sees one screen and must understand it in a second.

## Direction contract
THESIS: The laptop wears an enamel door sign. One status plate says what state the guard is in. Everything else is a quiet, legible control panel. Refuses the default dark "security console" with neon and radar sweeps.
OWN-WORLD: Porcelain ground, ink text, a cobalt enamel plate with a hairline inner border and four screw dots. Signal orange only when someone is there. Outcomes are stamped onto incidents (Warned, Locked) like rubber stamps.
STORY: Owner sees "Guarding" on cobalt, checks the mode, leaves. Back home, they scan stamped incidents. The intruder sees PRIVATE and learns they've been recorded.
FIRST VIEWPORT: Status plate full-width at the top (about 170 px tall), the primary action on the plate, the response segmented control right under it, then the settings rows.
FORM: Enamel signage (the assigned direction). Raise from the spectrogram challenger: state is carried by form as well as colour (solid border = armed, dashed = arming, double border = alert). Raise from the ticket-wallet challenger: incident outcomes are stamps, and nothing disappears.
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance.

## Tokens (`ui/theme.py`)
| token | value | use |
|---|---|---|
| ground | #F3F4F6 | window background |
| raised | #FFFFFF | inputs, menu |
| line | #DFE2E8 | 1 px row dividers |
| line-strong | #C9CDD5 | control borders, toggle off |
| ink | #14171F | primary text, selected segment |
| ink-2 | #5A6170 | secondary text (≥4.5:1 on ground) |
| cobalt | #1F3FAE | armed plate, toggle on, focus ring, primary button |
| cobalt-hover | #19348F | |
| cobalt-ink | #D6DDF5 | secondary text on cobalt (no opacity on text) |
| bone | #E4E7EC | disarmed plate fill |
| signal | #C2410C | alert plate, "Warned" stamp |
| signal-ink | #FFE6D9 | secondary text on signal |
| error-bg / error-ink | #FFF1E8 / #9A3412 | inline errors and banners |

Font: "Segoe UI Variable Text" for body (13 px), "Segoe UI Variable Display" semibold for the plate headline (28 px) and wizard titles (20 px); fallback "Segoe UI". Section headings: 11 px semibold caps, letter-spacing 0.08em, ink-2. These are headings, not kickers above headings. Spacing: 16 px row padding, 8 px within groups, 24 px between sections. Radius 8 px controls, 14 px plate. Never use opacity for text colour.

## Widgets (`ui/widgets.py`)
- Toggle: 40×22 pill, knob 16 px; on = cobalt with white knob on the right, off = line-strong with white knob on the left. Knob animates 120 ms OutCubic. Keyboard focusable, Space toggles, 2 px cobalt focus ring. Emits `toggled(bool)`. Has an accessible name.
- Segmented: rounded 8 px group with a line-strong border; selected = ink fill with white text, others ink-2. Arrow keys move the selection. Tooltips per option. Emits `changed(str)`.
- Plate: rounded 14 px fill, 1 px inner border inset 6 px at 55 % white (or ink for bone), four 6 px screw dots 12 px in from the corners. States:
  - disarmed: bone fill, ink text. Headline "Not guarding". Sub: "Arm it before you leave." Button "Arm" (cobalt).
  - arming: cobalt fill, **dashed** inner border. Headline "Arming in 23 s". Sub: "Step away. It starts watching when this reaches zero." Button "Cancel" (white).
  - armed: cobalt fill, solid inner border. Caps line "ARMED SINCE 09:14 · DETER". Headline "Guarding". Sub: sensor summary ("Camera, input and charger watched · phone connected"; it names anything in error). Buttons "Disarm" (white fill, cobalt text) and "Test alert" (outline white).
  - alert (incident open): signal fill, **double** inner border. Headline "Someone's here". Sub "Incident #12 · 3 photos sent · 11:02". Button "Disarm".
- Stamp: 10.5 px semibold caps, 1.5 px border, radius 3, rotated −3°. Warned = signal, Locked = ink, Alerted (silent) = ink-2, Queued (not sent yet) = dashed ink-2.
- Section: caps heading + rows separated by `line`.

## Dashboard (`ui/dashboard.py`), 440×720, min 400×560, one scroll column
Title row: peephole glyph + "Peephole". Then the Plate. Then these sections:
1. Response: Segmented Silent / Deter / Lockdown. Below it, one ink-2 line describing the selected mode: Silent "Takes photos and alerts your phone. Nothing on screen." Deter "Also shows a warning and speaks it aloud." Lockdown "Also locks Windows right after the first photo."
2. Sensors: Camera watch (toggle), Keyboard and mouse (toggle), Charger unplugged (toggle), Motion sensitivity (slider 1–10 with numeric value).
3. Timing: Arm delay, Cooldown, Photos per incident, Audio clip (seconds, 0 = off). Compact spin boxes with units.
4. Warning: one-line text field for the warning message + "Preview" button (shows the overlay for 5 s, speaks it).
5. Phone: Telegram row ("Connected to @bot" in ink, or an error in error-ink plus a "Fix" button that opens the wizard's Telegram step), "Send test message" button. Google Drive toggle with a status line.
6. Incidents: latest 20. Row = 44×33 thumbnail, title (reason, face tag), meta line (time · n photos · audio s · merged n), stamp on the right. Click opens the photo; a context action opens its folder. Empty state: "No incidents yet. Use Test alert to see what your phone receives."
7. Footer: Start with Windows (toggle), "Open captures folder", "Run setup again", version text.
Changing a setting saves at once (debounced 400 ms) and calls `guard.apply_settings`. While armed, opening the dashboard from the tray asks for the PIN first, and so do Disarm and changing settings.

## Tray (`ui/tray.py`)
Icon drawn by `icons.py`, 16 and 32 px: disarmed = ink ring with an ink pupil on transparent; arming = cobalt dashed ring; armed = cobalt disc with a white pupil; alert = signal disc with a white pupil. Tooltip "Peephole — Guarding (Deter)". Menu (QSS-styled; checkable items use the pill indicator pixmaps from icons.py): "Armed" (checkable; unchecking asks for the PIN), a "Response" caps label with three exclusive checkable items, separator, "Open dashboard", "Quit". Left click opens the dashboard. Closing the dashboard hides it to the tray; the first time, a tray balloon says "Peephole is still running in the tray."

## Warning overlay (`ui/overlay.py`)
One frameless, always-on-top, full-screen window per screen; cobalt background; an enamel inner border inset 24 px (radius 18) with screws. Centre stack: peephole glyph (72 px ring, 3 px stroke, 22 px pupil), "PRIVATE" (14 px caps, 0.2em tracking, cobalt-ink), message (34 px semibold white, max width 760, centred, wraps), sub line (15 px cobalt-ink). Fades in over 180 ms. Ignores Esc and close (closeEvent ignored while active). Hidden by `hide_warning()`, by disarm, or after `overlay_seconds`. `show_warning`/`hide_warning` are safe to call from any thread (they emit Qt signals).

## Wizard (`ui/wizard.py`), 520×620
Steps: Welcome → PIN → Telegram → Google Drive (optional) → Reference photos → Ready. Each step: 20 px title, 13 px ink-2 body (≤3 short lines), content, footer with Back (ghost) and Continue (cobalt). Errors show inline under the field in error-ink and say how to recover.
- Welcome: what it does and that everything stays on this laptop except what it sends to your Telegram (and Drive if you turn it on).
- PIN: PIN + confirm (masked, 4–12 digits). "You'll need this to disarm or quit on this laptop."
- Telegram: 3 numbered short instructions (open @BotFather, /newbot, paste the token). Token field (masked) + "Check" → "Found @name". Then "Send /start to @name in Telegram" with live waiting text → "Found chat: Alen" → "Use this chat" → sends "Peephole is connected." Token and chat id go to keyring only.
- Drive: "Skip" is prominent. "Choose client file…" (the OAuth desktop client JSON) → "Connect" (opens the browser) → "Connected" status.
- Reference photos: 320×240 live preview (QTimer, ~15 fps, only on this step), count 5–10 (default 8), "Start capture" takes one frame per 0.8 s and keeps only frames with exactly one face. Progress "5 of 8". "Retake". Then trains the face model and sends the photos to Telegram (and Drive).
- Ready: response mode segmented, arm delay, "Arm now" (cobalt) and "Finish".
