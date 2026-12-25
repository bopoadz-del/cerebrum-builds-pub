"""In-process worker daemon: due alerts and outbox retry without duplicating sent notices."""
from __future__ import annotations

import logging
import threading

from app import config
from app.services import alert_service

log = logging.getLogger(__name__)
_stop = threading.Event()
_thread: threading.Thread | None = None
_lock = threading.Lock()


def _loop() -> None:
    interval = config.worker_interval_seconds()
    while not _stop.wait(interval):
        try:
            alert_service.run_worker_cycle(None)
        except Exception:  # noqa: BLE001
            log.exception("worker cycle failed; the next interval retries open notices")


def start_worker() -> threading.Thread:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return _thread
        _stop.clear()
        _thread = threading.Thread(target=_loop, name="maintenance-worker", daemon=True)
        _thread.start()
        return _thread


def stop_worker() -> None:
    _stop.set()
