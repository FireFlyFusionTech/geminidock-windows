"""Thread-owned OS lock. Only a successful wait allows a new SQLite epoch."""

import os
from contextlib import contextmanager

from .contracts import DockError, digest
from .db import identity, uid


@contextmanager
def mutex(home, wait_ms=0, *, live=False):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes as w

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel.CreateMutexW
        create.argtypes = (w.LPVOID, w.BOOL, w.LPCWSTR)
        create.restype = w.HANDLE
        wait = kernel.WaitForSingleObject
        wait.argtypes = (w.HANDLE, w.DWORD)
        wait.restype = w.DWORD
        kernel.ReleaseMutex.argtypes = (w.HANDLE,)
        kernel.CloseHandle.argtypes = (w.HANDLE,)
        scope = "Live" if live else "Mock." + digest(identity(home))
        handle = create(None, False, "Global\\GeminiDockSilent." + scope)
        if not handle:
            raise DockError("MUTEX_UNAVAILABLE")
        try:
            outcome = wait(handle, wait_ms)
            if outcome not in (0, 0x80):
                raise DockError("WORKER_BUSY" if outcome == 258 else "MUTEX_UNAVAILABLE")
            try:
                yield outcome == 0x80
            finally:
                kernel.ReleaseMutex(handle)
        finally:
            kernel.CloseHandle(handle)
    else:
        import fcntl
        import time

        with (home / "worker.lock").open("a+b") as fp:
            deadline = time.monotonic() + wait_ms / 1000
            while True:
                try:
                    fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise DockError("WORKER_BUSY") from None
                    time.sleep(0.05)
            yield False


@contextmanager
def lease(db, wait_ms=0):
    with mutex(db.home, wait_ms):
        db.check()
        owner = uid("worker_")
        with db.tx(write=True) as c:
            c.execute(
                "UPDATE worker_state SET epoch=epoch+1,owner=?,heartbeat=? WHERE id=1",
                (owner, db.clock()),
            )
            epoch = c.execute("SELECT epoch FROM worker_state").fetchone()[0]
        try:
            yield owner, epoch
        finally:
            with db.tx(write=True) as c:
                c.execute(
                    "UPDATE worker_state SET owner=NULL,heartbeat=? WHERE owner=? AND epoch=?",
                    (db.clock(), owner, epoch),
                )
