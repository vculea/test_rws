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