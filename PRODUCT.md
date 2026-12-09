# Product

<!-- impeccable:product-schema 1 -->

## Platform

windows-desktop (native Qt app + system tray; not web)

## Stack

delegated: Python 3.12 + PySide6 (one process runs the dashboard, tray, wizard and warning overlay), OpenCV, sounddevice. Local only. Chosen for a dependable tray, a full-screen overlay and webcam/mic access from one runtime.

## Users and job

One owner guarding their own Windows laptop while they're away (a day up to a 10-day trip), with background tasks left running. They set it up once at the desk, arm it, walk away, and from then on deal with it only from their phone through Telegram. The dashboard gets opened rarely, so it must read at a glance: is it armed, what mode, what happened.

A second audience sees one screen only: someone else at the laptop, who gets the warning overlay and spoken warning. It has one second to say "you are being recorded, the owner knows".

## Mechanism

Cheap sensors (input-idle polling, low-fps grayscale motion, charger unplug) open an *incident*. The incident captures a few timestamped photos plus an audio clip, tags faces as owner/unknown, responds according to the mode (silent / deter / lockdown) and alerts the phone. The owner can answer back live (/warn, /lock, /snap). Repeat triggers fold into one incident, so the phone isn't flooded.

## Constraints (confirmed)

- Everything is processed and stored on the device. Telegram is the alert channel; Google Drive is an optional upload target the owner turns on.
- No paid APIs. No hard-coded secrets.
- Low CPU while armed. Keeps working with the display off.
- Owner face match only tags captures; it never silences alerts.
- Three response modes: silent, deter (default), lockdown.

## Voice

Calm, short, factual. Owner-facing copy states the state and the next action. Intruder-facing copy is firm and plain, with no threats or theatrics.

## Open decisions

- Visual world: not chosen yet (the user asked for clean, uncluttered, minimalist, highly readable, "cute toggles").
