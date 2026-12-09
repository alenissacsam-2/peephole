"""Restart-on-crash threads, excepthooks."""

import logging
import sys
import threading
from collections.abc import Callable

log = logging.getLogger("peephole")


def supervise(name: str, fn: Callable[[threading.Event], None], stop: threading.Event) -> threading.Thread:
    def run() -> None:
        delay = 1.0
        while not stop.is_set():
            try:
                fn(stop)
                return
            except Exception:
                log.exception("%s crashed; restarting in %.0fs", name, delay)
            if stop.wait(delay):
                return
            delay = min(delay * 2, 30.0)

    t = threading.Thread(target=run, name=name, daemon=True)
    t.start()
    return t


def install_excepthooks() -> None:
    def sys_hook(et, ev, tb):
        log.critical("uncaught exception", exc_info=(et, ev, tb))

    def thread_hook(args):
        log.critical(
            "uncaught exception in thread %s",
            args.thread.name if args.thread else "?",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = sys_hook
    threading.excepthook = thread_hook
