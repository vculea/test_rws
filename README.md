# test_rws

## Setup: LibreTranslate

The project uses a local [LibreTranslate](https://github.com/LibreTranslate/LibreTranslate) instance (languages: `en`, `es`, `fr`).

Start it with Docker Compose:

```sh
docker compose up -d
```

Equivalent `docker run` command:

```sh
docker run -d --name lt -p 5000:5000 -e LT_LOAD_ONLY=en,es,fr -e LT_CHAR_LIMIT=500 -e LT_REQ_LIMIT=10 libretranslate/libretranslate
```

The first start downloads the language models and can take ~10 minutes. Until then,
requests fail with `ERR_EMPTY_RESPONSE`. The instance is ready when this returns `200`:

```sh
curl -s -o /dev/null -w "%{http_code}" http://localhost:5000/languages
```

Stop it with `docker compose down` (or `docker rm -f lt` if started with `docker run`).

## Tests

Black-box API tests (pytest + requests + jsonschema) live in `tests/`. They check status codes and the response schema, not translated text.

```sh
pip install -r requirements-test.txt
BASE_URL=http://localhost:5000 python -m pytest tests -v
```

- `BASE_URL` defaults to `http://localhost:5000`. The session waits for `/languages` to return `200` (up to `READY_TIMEOUT` seconds, default 900).
- `LT_CHAR_LIMIT` (default `500`) and `LT_REQ_LIMIT` (default `10`) must match the instance settings.
- The 429 test exhausts the per-minute quota. The other tests wait the quota out (up to 90 s, polling every 5 s) if they get a `429`, so the suite can be re-run back to back; a re-run right after a previous one takes about a minute longer.

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the production brief (Kubernetes risks, testability, CI/CD, troubleshooting).

## Execution proof

Run against the live instance started with the commands above (`LT_LOAD_ONLY=en,es,fr`, `LT_CHAR_LIMIT=500`, `LT_REQ_LIMIT=10`); full log in [docs/execution-proof.txt](docs/execution-proof.txt):

```text
$ BASE_URL=http://localhost:5000 python -m pytest tests -v
============================= test session starts =============================
platform win32 -- Python 3.13.15, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\PROJECTS\test_rws
collecting ... collected 6 items

tests/test_translate_api.py::test_valid_payload_returns_200_and_schema PASSED [ 16%]
tests/test_translate_api.py::test_missing_q_returns_400 PASSED           [ 33%]
tests/test_translate_api.py::test_unknown_language_returns_400 PASSED    [ 50%]
tests/test_translate_api.py::test_text_at_char_limit_returns_200 PASSED  [ 66%]
tests/test_translate_api.py::test_text_over_char_limit_returns_400 PASSED [ 83%]
tests/test_translate_api.py::test_too_many_requests_returns_429 PASSED   [100%]

============================== 6 passed in 0.44s ==============================
```