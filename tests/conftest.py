"""Auto-start the uc_mock backend for UI API tests (no external Java/UC needed).

Sets UC_BACKEND=mock so `make test` works standalone, not just after `make sync`.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        try:
            s.connect(("127.0.0.1", port))
            return True
        except OSError:
            return False


@pytest.fixture(scope="session", autouse=True)
def _mock_backend():
    os.environ.setdefault("UC_BACKEND", "mock")
    proc = None
    if not _port_open(8090):
        py = sys.executable
        proc = subprocess.Popen([py, "-m", "uvicorn", "uc_mock.server:app", "--port", "8090"],
                                cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(30):
            if _port_open(8090):
                break
            time.sleep(0.3)
    yield
    if proc:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()