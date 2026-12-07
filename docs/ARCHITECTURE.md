# Architectural Brief

Scope: LibreTranslate behind a load balancer in Kubernetes, multiple replicas.
*(observed)* marks facts verified on the local test instance (4 gunicorn workers, `LT_REQ_LIMIT=10`).

## 1. Production deployment: risks and safeguards

- **Rate limit state is per process.** The limiter uses in-memory storage by default. *(observed)* In a fresh
  window the first `429` appeared only at request 38 despite a limit of 10/min (about 10 x 4 workers), because
  each of the 4 workers counts separately; the `429` body is `{"error": "Slowdown: 10 per 1 minute"}` with no
  `Retry-After` header. Workers are also recycled (`--max-requests 250` in the image entrypoint), which resets their counters.
  With N pods x W workers the real limit is about `limit x N x W` and shifts on every scale, restart or recycle.
  *Safeguard:* shared Redis via `--req-limit-storage` (and `--shared-storage`); load-test that the first `429`
  appears at the configured limit through the LB.
- **API keys are per replica.** The default keys DB is a local SQLite file, so a key created or revoked on one pod
  is unknown to the others (intermittent invalid-key errors). *Safeguard:* `--api-keys-remote` or a shared store;
  test create/use/revoke across all replicas.
- **Client identity behind the LB.** Without API keys, limits are keyed on the remote address, so every client
  looks like the LB (with API keys they are keyed per key).
  *Safeguard:* `--trust-forwarded-for` only if the LB is the sole ingress and overwrites `X-Forwarded-For`
  (the first entry is used, so it can be spoofed to bypass limits).
- **Model initialization.** *(observed)* First start downloads ~550 MB (~10 min) and the port answers
  `ERR_EMPTY_RESPONSE` meanwhile. *Safeguard:* bake models into the image, long `startupProbe`, and a
  `readinessProbe` doing a real `/translate` (verified in the source: `/health` always returns `{"status":"ok"}` and does not check models, so it is not a readiness signal).
- **Routing and resources.** Round-robin spreads one client over all pods; translation cost is uneven; workers
  are separate processes (`--workers` = `LT_THREADS`), so memory must be measured under load, not assumed
  (*(observed)* ~800 MiB for the container at idle, 4 workers, 3 languages); CPU throttling and OOM show up as `500`s.
  *Safeguard:* least-request balancing, graceful shutdown, `maxUnavailable: 0`, memory limits from measurements,
  HPA on CPU/latency, caps via `--char-limit` and `--batch-limit`.
- **Exposure and visibility.** Protect `/metrics` (`--metrics-auth-token`), disable the web UI if unused,
  scrape every pod and alert on `429`/`5xx` rate, p95 latency, restarts.

## 2. Testability: the one change

**Make the translation engine and language list injectable into `create_app`.**
`create_app(args)` exists, but languages come from `load_languages()` and translation goes to the global Argos
packages, so any test wanting a real `200` needs the full models.
Add a small interface (`languages()`, `translate(text, source, target)`), keep Argos as the default, and accept
another implementation in `create_app(args, engine=...)`.

- Validation, size-limit, API-key and rate-limit tests run in milliseconds, with no downloads, on every commit.
- Deterministic: no dependence on model output or cold start; failures (engine raises, slow, empty) can be
  injected, which is how intermittent `500`s become testable.
- Fast contract tests on a fake, plus a small smoke suite (like `tests/`) on the real image.

## 3. CI/CD: no model download in PR builds

1. A separate pipeline (nightly and on Dockerfile/language changes) builds an image with models baked in
   (start once with `--update-models` during the build), versioned and pushed to the registry.
2. PR builds only pull that image (seconds); layer cache and a CI cache for
   `~/.local/share/argos-translate` as fallback.
3. PRs run the fast fake-engine tests plus the real-image smoke suite; full real-model runs are scheduled.
4. Wait for readiness by polling `/languages` with a timeout (as the `wait_for_instance` fixture does), never a fixed `sleep`.
5. Pin the base image digest and model versions for reproducibility.

## 4. Troubleshooting: intermittent HTTP 500 with green CI

CI has one warm instance, no load and no shared state, so look at what it lacks. Check, in order:

1. **Pattern:** 500s by pod, endpoint, language pair, client and time (one pod = bad node/OOM/partial model; all pods = dependency or deploy).
2. **Kubernetes events:** restarts, `OOMKilled`, failed probes, rollouts, HPA scale events.
3. **App logs** at the 500 timestamps: stack traces, missing model/unsupported pair, gunicorn worker timeouts or reboots.
4. **Resources:** memory vs limit, CPU throttling, p95/p99 latency.
5. **LB/ingress logs:** is the 500 from the app or the LB (upstream reset, no healthy backend, not-ready pod)?
6. **Redis/shared storage:** latency and connection errors.
7. **Inputs and drift:** shared size/language/batch among failures; image digest, env and models per pod vs what CI tested.

## 5. Execution proof

See [`execution-proof.txt`](./execution-proof.txt): the suite passing against a running instance.
