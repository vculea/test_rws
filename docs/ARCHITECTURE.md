# Architectural Brief

Scope: LibreTranslate behind a load balancer in Kubernetes with multiple replicas.
Facts marked *(observed)* were verified against the local instance used for the tests
(`libretranslate/libretranslate`, 4 gunicorn workers, `LT_REQ_LIMIT=10`, `LT_CHAR_LIMIT=500`).

## 1. Production deployment: risks and safeguards

| Area | Risk / failure mode to investigate | Safeguard |
|---|---|---|
| **Rate limit state** | The limiter keeps counters in process memory by default (`--req-limit-storage` defaults to `memory://`). *(observed)* With 4 workers, 10 req/min was not enforced at 10: 25 consecutive requests returned no `429` at all, and a `429` only showed up later and unevenly, because each worker counts separately. With N pods x W workers the effective limit is roughly `LT_REQ_LIMIT x N x W`, and it changes on every scale event or restart. | Point `--req-limit-storage` at a shared Redis (`redis://...`). Load-test it: send N x W x limit requests through the LB and assert the first `429` appears at the configured limit. |
| **API keys** | `--api-keys` uses a local SQLite file (`--api-keys-db-path`). Each replica has its own copy, so a key created or revoked on one pod is unknown to others, giving intermittent `400 invalid key` through the LB. | Use `--api-keys-remote` (central service) or a shared, single-writer store. Never bake the DB into the image. Test: create, use and revoke a key while hitting all replicas. |
| **Shared state beyond limits** | `--shared-storage` (multi-process data, e.g. metrics) and the flood/ban logic are also per instance unless configured. | Configure `--shared-storage` with Redis. Decide explicitly which state is allowed to be per pod. |
| **Client identity** | Rate limits are keyed on the remote address. Behind a LB every client looks like the LB's IP, so one client can exhaust the quota for everybody (or limits never trigger). | Enable `--trust-forwarded-for` only when the LB is the sole ingress and overwrites `X-Forwarded-For`; otherwise clients can spoof it to bypass limits. Verify with a request carrying a forged header. |
| **Model initialization** | Models are downloaded at first start. *(observed)* ~10 min and ~550 MB for 3 languages, during which the port returns `ERR_EMPTY_RESPONSE`. Without a readiness gate the LB routes traffic to pods that cannot answer. Downloading on every pod start also hits the upstream package index at scale (rate limits, outages, supply-chain exposure). | Bake models into the image or mount them from a read-only volume (`--load-only` to limit size). Use a `startupProbe` with a long budget and a `readinessProbe` that performs a real `/translate` (not verified here whether `/health` reflects model loading, so do not rely on it alone). Pin versions. |
| **Request routing** | Round-robin spreads one client across pods (see rate limit above). Long translations are not interchangeable with cheap calls, so least-connections routing is better than round-robin. Rolling updates can kill in-flight requests. | Least-request balancing, `preStop` sleep plus graceful shutdown, `maxUnavailable: 0`, PodDisruptionBudget. |
| **Resource contention** | Translation is CPU/RAM heavy. Each worker loads its own copy of the models, so memory scales with workers x languages. *(observed)* 552 MB of models on disk for 3 languages. CPU throttling from low limits turns into timeouts and `500`s; OOM kills cause restarts that restart the model load. | Size memory per worker x model, set requests = limits for memory, avoid tight CPU limits, scale on CPU/latency (HPA), and cap `--char-limit`, `--batch-limit` and file translation (`--disable-files-translation`) to bound per-request cost. |
| **Exposure** | Web UI, file translation and `/metrics` are exposed by default. | `--disable-web-ui` if unused, protect metrics with `--metrics-auth-token`, put auth/WAF at the ingress. |
| **Observability** | Per-pod counters make fleet-wide behaviour invisible. | Enable `--metrics`, scrape every pod, alert on `429` rate, `5xx` rate, p95 latency, restarts and readiness flaps. |

## 2. Testability: the one change

**Make the translation engine and language list injectable into `create_app`.**

Today `create_app(args)` already exists, but languages come from `load_languages()` and the translation call
goes straight to the global Argos Translate packages. Any test that wants a real `200` therefore needs the
full models (~550 MB, ~10 min cold start).

Change: define a small interface (`languages()`, `translate(text, source, target)`) with the Argos
implementation as the default, and let `create_app(args, engine=...)` accept a different one.

Why this one:
- **Fast, hermetic tests.** A fake engine makes validation (`400`), size limits, API-key and rate-limit
  tests run in milliseconds with no downloads, so they can run on every commit.
- **Deterministic.** Tests stop depending on translation output, model versions and cold-start timing.
  Failure injection (engine raises, is slow, returns empty) becomes possible, which is exactly the
  intermittent-`500` behaviour that is untestable against real models.
- **Clear split.** Fast contract tests against the fake; a small smoke suite (like `tests/` here) against
  the real image to prove the models actually load and translate.

## 3. CI/CD: removing the model download from PR builds

Goal: a PR build never downloads models from the internet.

1. **Build once, bake the models.** A separate pipeline (nightly, and on changes to the Dockerfile or
   language list) builds an image with `LT_LOAD_ONLY=en,es,fr` and the models already installed
   (start it once with `--update-models` during the build), tagged by version and pushed to the registry. That image is the
   only place the download happens.
2. **PR builds pull the prebuilt image.** Pulling a cached image layer takes seconds. The PR only
   rebuilds the thin layers that changed.
3. **Cache layers and models.** Use registry/BuildKit layer cache, and a CI cache (or mounted volume) for
   `~/.local/share/argos-translate` keyed on the language list and library version, as a fallback.
4. **Tiered tests.** PRs run the fast fake-engine tests (section 2) plus the real-image smoke suite;
   the full real-model run is scheduled.
5. **Readiness gate in the job.** Start the container, poll `/languages` (as the `wait_for_instance`
   fixture does) with a timeout, then run tests. No fixed `sleep`.
6. **Reproducibility.** Pin the base image digest and the model versions so a cache hit and a cache miss
   produce the same behaviour.

## 4. Production troubleshooting: intermittent HTTP 500 with green CI

Why CI is green: CI runs against one instance, a single warm worker, no load, few languages and
no shared state. Intermittent production `500`s usually come from what CI does not have.

Check first, in this order:

1. **Scope the pattern.** Error rate by pod, by worker, by endpoint, by language pair, by client and by
   time. One pod only means a bad node, OOM or a partial model load; all pods means a dependency or a
   deploy.
2. **Kubernetes events:** restarts, `OOMKilled`, `CrashLoopBackOff`, failed probes, recent rollouts, HPA
   scale events, node pressure. Correlate with the 500 spikes.
3. **Application logs** at the 500 timestamps: stack traces from the translate path, "model not found" /
   unsupported pair errors, and gunicorn worker timeouts or `Booting worker` lines (workers being recycled).
4. **Resource metrics:** memory per pod versus limit, CPU throttling, request latency p95/p99. Timeouts
   and OOM show up as `500`/`502`/`504` at the LB.
5. **Load balancer / ingress logs:** distinguish a `500` produced by the app from one produced by the LB
   (upstream reset, no healthy backend, timeout). Check whether the LB routed to a pod that was not ready.
6. **Dependencies:** Redis (rate-limit/shared storage) latency, connection errors and failovers. A limiter
   that cannot reach its storage can fail requests.
7. **Inputs:** do failing requests share size, language, characters or batch size? Compare against the
   boundaries covered by the tests.
8. **Deployment drift:** image digest, environment values and model versions per pod, compared with what
   CI tested.

Follow-up: add the missing signal (error budget alert on 5xx, per-pod dashboards, trace IDs through the
LB) and a regression test for the root cause.

## 5. Execution proof

See [`execution-proof.txt`](./execution-proof.txt): the test suite passing against a running instance.
