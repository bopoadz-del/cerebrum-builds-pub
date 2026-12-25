"""In-process worker daemon: due alerts and outbox retry without duplicating sent notices."""
from __future__ import annotations

import logging
import threading

from app import config
from app.services import alert_service

log = logging.getLogger(__name__)
_stop = threading.Event()
_wake = threading.Event()
_thread: threading.Thread | None = None
_lock = threading.Lock()


def _loop() -> None:
    while not _stop.is_set():
        interval = config.worker_interval_seconds()
        woken = _wake.wait(timeout=interval)
        if _stop.is_set():
            break
        _wake.clear()
        try:
            alert_service.run_worker_cycle(None)
        except Exception:  # noqa: BLE001
            log.exception("worker cycle failed; the next interval retries open notices")
        if woken:
            # A wake only brings the next pass forward; the interval then applies again.
            continue


def wake_worker() -> None:
    """Ask the running worker daemon to make its pass soon (never delivers in the request)."""
    _wake.set()


def start_worker() -> threading.Thread:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return _thread
        _stop.clear()
        _wake.clear()
        _thread = threading.Thread(target=_loop, name="maintenance-worker", daemon=True)
        _thread.start()
        return _thread


def stop_worker() -> None:
    _stop.set()
    _wake.set()
