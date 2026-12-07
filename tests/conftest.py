import os
import time

import pytest
import requests

BASE_URL = os.environ.get("BASE_URL", "http://localhost:5000").rstrip("/")
READY_TIMEOUT = float(os.environ.get("READY_TIMEOUT", "900"))
READY_INTERVAL = 5


@pytest.fixture(scope="session")
def base_url():
    return BASE_URL


@pytest.fixture(scope="session", autouse=True)
def wait_for_instance(base_url):
    """Wait until LibreTranslate answers /languages with 200; abort the run on timeout."""
    deadline = time.monotonic() + READY_TIMEOUT
    last_error = None
    while time.monotonic() < deadline:
        try:
            if requests.get(f"{base_url}/languages", timeout=10).status_code == 200:
                return
            last_error = "non-200 status"
        except requests.RequestException as exc:
            last_error = exc
        time.sleep(READY_INTERVAL)
    pytest.exit(
        f"LibreTranslate at {base_url} not ready after {READY_TIMEOUT}s: {last_error}",
        returncode=1,
    )
