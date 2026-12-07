import os

import jsonschema
import pytest
import requests

CHAR_LIMIT = int(os.environ.get("LT_CHAR_LIMIT", "500"))
REQ_LIMIT = int(os.environ.get("LT_REQ_LIMIT", "10"))
MAX_RATE_LIMIT_PROBES = 200

TRANSLATE_RESPONSE_SCHEMA = {
    "type": "object",
    "required": ["translatedText"],
    "properties": {"translatedText": {"type": "string"}},
}


def post_translate(base_url, payload):
    return requests.post(f"{base_url}/translate", json=payload, timeout=60)


def test_valid_payload_returns_200_and_schema(base_url):
    response = post_translate(base_url, {"q": "Hello", "source": "en", "target": "es"})

    assert response.status_code == 200
    jsonschema.validate(response.json(), TRANSLATE_RESPONSE_SCHEMA)


def test_missing_q_returns_400(base_url):
    response = post_translate(base_url, {"source": "en", "target": "es"})

    assert response.status_code == 400


def test_unknown_language_returns_400(base_url):
    response = post_translate(base_url, {"q": "Hello", "source": "en", "target": "xx"})

    assert response.status_code == 400


def test_text_over_char_limit_returns_400(base_url):
    response = post_translate(
        base_url, {"q": "a" * (CHAR_LIMIT + 1), "source": "en", "target": "es"}
    )

    assert response.status_code == 400


# Must stay the last test: it exhausts the per-minute request quota (LT_REQ_LIMIT)
# for this client, so the suite must not be re-run within ~60s of it.
# The limiter counts per gunicorn worker, so the 429 may only appear after
# REQ_LIMIT * workers requests; keep sending until it shows up, up to a cap.
def test_too_many_requests_returns_429(base_url):
    payload = {"q": "Hello", "source": "en", "target": "es"}
    for _ in range(MAX_RATE_LIMIT_PROBES):
        if post_translate(base_url, payload).status_code == 429:
            return
    pytest.fail(f"no 429 after {MAX_RATE_LIMIT_PROBES} requests (LT_REQ_LIMIT={REQ_LIMIT})")
