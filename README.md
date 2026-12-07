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
- The 429 test exhausts the per-minute quota, so wait ~60 seconds before running the suite again.

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the production brief (Kubernetes risks, testability, CI/CD, troubleshooting) and [docs/execution-proof.txt](docs/execution-proof.txt) for the test run against a live instance.