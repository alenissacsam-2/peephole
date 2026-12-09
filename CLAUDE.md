# Peephole

Windows-only Python 3.12 desktop app (PySide6 + OpenCV), managed with uv.

## Commands
- Install: `uv sync`
- Run: `uv run python -m peephole` (add `--minimized` for tray only, `--selfcheck` for a hardware/config report)
- UI preview: `uv run python -m peephole.ui.preview`
- Test: `uv run pytest -q`
- Build installer: `powershell -File packaging\build.ps1` (needs Inno Setup 6; writes `dist\Peephole-Setup-<version>.exe`)
- Lint: `uv run ruff check` and `uv run ruff format --check`

## Rules
- Contracts: `docs/SPEC.md` (module signatures), `docs/UI.md` (tokens, widgets, copy). Don't change a public signature without updating SPEC.
- Never hard-code or log secrets. Telegram token/chat id and Drive token come from `peephole.secretstore` only.
- Use `opencv-contrib-python-headless`, never `opencv-python`: the non-headless wheel ships Qt and breaks PySide6.
- Core and sensors are Qt-free. UI talks to `Guard` only; worker-thread → UI goes through Qt signals.
- Every long-running loop runs under `core.supervise.supervise` and takes a `threading.Event` stop flag.
- Tests set `PEEPHOLE_HOME` to a tmp dir (see `tests/conftest.py`); never touch the real `%LOCALAPPDATA%\Peephole` or keyring in tests.
- Update `filemap.md` when you add or move a file.

Plan and status: `docs/PLAN.md`. Navigation: `filemap.md`.
