import os
import time

import jsonschema
import pytest
import requests

CHAR_LIMIT = int(os.environ.get("LT_CHAR_LIMIT", "500"))
REQ_LIMIT = int(os.environ.get("LT_REQ_LIMIT", "10"))
MAX_RATE_LIMIT_PROBES = 200
# The quota window is one minute and the server sends no Retry-After header,
# so a client that hit the limit has to poll until the window reopens.
QUOTA_WAIT_SECONDS = 90
QUOTA_POLL_SECONDS = 5

TRANSLATE_RESPONSE_SCHEMA = {
    "type": "object",
    "required": ["translatedText"],
    "properties": {"translatedText": {"type": "string"}},
}

ERROR_RESPONSE_SCHEMA = {
    "type": "object",
    "required": ["error"],
    "properties": {"error": {"type": "string", "minLength": 1}},
}


def post_translate(base_url, payload, wait_for_quota=True):
    """POST /translate; unless disabled, wait out a 429 left by a previous run."""
    deadline = time.monotonic() + QUOTA_WAIT_SECONDS
    while True:
        response = requests.post(f"{base_url}/translate", json=payload, timeout=60)
        if (
            response.status_code != 429
            or not wait_for_quota
            or time.monotonic() >= deadline
        ):
            return response
        time.sleep(QUOTA_POLL_SECONDS)


def assert_error(response, status_code):
    assert response.status_code == status_code
    jsonschema.validate(response.json(), ERROR_RESPONSE_SCHEMA)


def test_valid_payload_returns_200_and_schema(base_url):
    response = post_translate(base_url, {"q": "Hello", "source": "en", "target": "es"})

    assert response.status_code == 200
    jsonschema.validate(response.json(), TRANSLATE_RESPONSE_SCHEMA)


def test_missing_q_returns_400(base_url):
    response = post_translate(base_url, {"source": "en", "target": "es"})

    assert_error(response, 400)


def test_unknown_language_returns_400(base_url):
    response = post_translate(base_url, {"q": "Hello", "source": "en", "target": "xx"})

    assert_error(response, 400)


def test_text_at_char_limit_returns_200(base_url):
    response = post_translate(
        base_url, {"q": "a" * CHAR_LIMIT, "source": "en", "target": "es"}
    )

    assert response.status_code == 200
    jsonschema.validate(response.json(), TRANSLATE_RESPONSE_SCHEMA)


def test_text_over_char_limit_returns_400(base_url):
    response = post_translate(
        base_url, {"q": "a" * (CHAR_LIMIT + 1), "source": "en", "target": "es"}
    )

    assert_error(response, 400)


# Must stay the last test: it exhausts the per-minute request quota (LT_REQ_LIMIT)
# for this client. Later runs recover because post_translate waits the quota out.
# The limiter counts per gunicorn worker, so the 429 may only appear after
# REQ_LIMIT * workers requests; keep sending until it shows up, up to a cap.
def test_too_many_requests_returns_429(base_url):
    payload = {"q": "Hello", "source": "en", "target": "es"}
    for _ in range(MAX_RATE_LIMIT_PROBES):
        response = post_translate(base_url, payload, wait_for_quota=False)
        if response.status_code == 429:
            jsonschema.validate(response.json(), ERROR_RESPONSE_SCHEMA)
            return
    pytest.fail(f"no 429 after {MAX_RATE_LIMIT_PROBES} requests (LT_REQ_LIMIT={REQ_LIMIT})")
