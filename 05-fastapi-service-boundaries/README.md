# Message/File Tracking API

C07 is a single-process, loopback engineering experiment using five synthetic transactions. It exposes an authenticated, rate-limited lookup and separate liveness and readiness probes.

From the repository root, enter the C07 project directory and install its dependencies. Run the remaining commands in this README from that directory.

```powershell
Set-Location .\05-fastapi-service-boundaries
python -m pip install -r requirements.txt
```

## Project structure

| Location | Responsibility |
| --- | --- |
| [`app/`](app/) | FastAPI construction, routes, request orchestration, and startup configuration |
| [`app/core/`](app/core/) | Authentication, body-size enforcement, correlation, logging, and rate limiting |
| [`app/models/`](app/models/) | Typed request and response contracts |
| [`app/services/`](app/services/) | Synthetic transaction lookup and the readiness predicate |
| [`tests/`](tests/) | API, middleware, and algorithm verification |

The numbered directory is the project working directory. Python resolves the `app` package from there. Use the same working directory for Uvicorn and pytest run configurations in PyCharm.

## Startup and authentication

Generate two distinct credentials in the PowerShell session that starts Uvicorn.

```powershell
$env:QUERY_API_KEY_CONSUMER_A = python -c "import secrets; print(secrets.token_urlsafe(32))"
$env:QUERY_API_KEY_CONSUMER_B = python -c "import secrets; print(secrets.token_urlsafe(32))"
Remove-Item Env:QUERY_SIMULATION_MODE, Env:QUERY_SIMULATION_DELAY_SECONDS, Env:QUERY_TIMEOUT_SECONDS -ErrorAction SilentlyContinue
Remove-Item Env:QUERY_RATE_LIMIT_PER_CONSUMER, Env:QUERY_RATE_LIMIT_GLOBAL, Env:QUERY_RATE_LIMIT_WINDOW_SECONDS -ErrorAction SilentlyContinue
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Missing, blank, or identical keys prevent startup. Restart the application to change keys. The keys identify `consumer-a` and `consumer-b`, which have identical read-only access. Send the credential in `X-API-Key`. Keep values in the local shell and out of shared output, screenshots, URLs, and source control.

The local experiment intentionally allows unauthenticated access to documentation and probes. Open Swagger UI, choose **Authorize**, and enter a configured key before calling `POST /query`. [Swagger UI](http://127.0.0.1:8000/docs) · [ReDoc](http://127.0.0.1:8000/redoc) · [OpenAPI JSON](http://127.0.0.1:8000/openapi.json)

Missing or invalid keys return HTTP `401`, `{"detail":"Invalid or missing API key"}`, and `WWW-Authenticate: APIKey`. `APIKey` is a lab-specific challenge. The body limiter can return `413` before authentication, and malformed JSON can return `422` during parsing. For parseable JSON, missing credentials return `401` before field validation.

The credentials are shared by logical consumers in this single-process lab. Production deployment would require transport security, secure credential storage and rotation, and abuse protection.

## Architecture and endpoints

```text
HTTP client → Uvicorn → outer ASGI correlation and completion logging
                          → FastAPI exception stack
                            → body-size middleware (enforces limit on POST /query)
                              ├─ GET /health → application response
                              ├─ GET /ready  → transaction-store check
                              ├─ documentation routes
                              └─ POST /query
                                 → JSON parsing → API-key dependency and model validation
                                 → atomic admission → async backend (execution deadline)
                                 → response validation → response
```

FastAPI can reject malformed JSON before the authentication dependency runs. A query reaches admission only after both authentication and validation succeed. The outer ASGI wrapper observes response starts from the entire FastAPI stack.

| Endpoint | Purpose | Authentication | Query quota |
| --- | --- | --- | --- |
| `POST /query` | Read-only, case-sensitive lookup | `X-API-Key` | Charged on admission |
| `GET /health` | Application liveness | None | Excluded |
| `GET /ready` | Internal store readiness | None | Excluded |
| `GET /docs` | Swagger UI | None | Excluded |
| `GET /redoc` | ReDoc | None | Excluded |
| `GET /openapi.json` | Generated API contract | None | Excluded |

### Operational probes

`GET /health` returns `200 {"status":"healthy"}` when the application can respond. It skips the readiness check. `GET /ready` returns `200 {"status":"ready"}` when the initialized application sees a non-empty transaction dictionary. An absent, empty, or wrong-type store returns `503 {"status":"not_ready"}`. An unexpected check exception follows the existing sanitized `500` contract.

The readiness check examines the store type and presence of data. Its guarantee ends there. Complete fixture validation, query success, and production capacity are outside the probe. Neither route performs a lookup, starts a backend deadline, or changes quota. Query simulation, an individual timeout, and quota exhaustion do not change the store check. Invalid mandatory startup settings prevent the service from starting. A stopped process cannot emit a probe response.

For a local check, request both routes without a key. Compare their distinct `X-Request-ID` values with logs whose `consumer_id` is null. Repeat after exhausting a query quota and confirm that queries still return `429` before expiration. Tests inject unavailable store state to verify readiness `503`. The running service has no readiness toggle.

## Startup configuration

These values are loaded at initialization. Invalid explicit values prevent startup. Restart to apply changes.

| Variable | Default | Accepted values |
| --- | --- | --- |
| `QUERY_API_KEY_CONSUMER_A` | Required | Non-blank UTF-8-encodable key, distinct from B |
| `QUERY_API_KEY_CONSUMER_B` | Required | Non-blank UTF-8-encodable key, distinct from A |
| `QUERY_TIMEOUT_SECONDS` | `5` | Finite positive seconds |
| `QUERY_SIMULATION_MODE` | `normal` | `normal`, `delay`, or `error` |
| `QUERY_SIMULATION_DELAY_SECONDS` | `6` | Finite non-negative seconds, used in `delay` mode |
| `QUERY_RATE_LIMIT_PER_CONSUMER` | `5` | Positive integer |
| `QUERY_RATE_LIMIT_GLOBAL` | `8` | Positive integer, independent of the consumer limit |
| `QUERY_RATE_LIMIT_WINDOW_SECONDS` | `60` | Finite positive seconds |

The test suite supplies ephemeral keys, isolated limiter instances, controlled clocks, and temporary backend substitutions. The sample simulation and quota settings below are local overrides.

## Request correlation and logs

Each HTTP request receives a server-generated UUID v4, including documentation requests and failures. Application responses carry exactly one `X-Request-ID` header. An incoming header does not set the ID.

The served ASGI callable `app.main:app` wraps the underlying FastAPI application so it can observe responses from the entire stack, including framework-generated `500` responses. For direct route or schema access, use `from app.main import fastapi_app`.

The `uvicorn.error.c07_requests` logger emits one JSON completion message per request. Match the response header to the `request_id` in the log, for example:

```json
{"event":"http_request","request_id":"9a7c2e16-d0e8-4f77-87d9-ec73de321a61","method":"POST","path":"/query","status_code":200,"duration_ms":0.74,"consumer_id":"consumer-a"}
```

`duration_ms` measures application-observed processing through ASGI completion. `status_code` is null when no response start was sent, and `consumer_id` is null when authentication did not resolve an identity. Request logs record the path without the query string and omit headers, bodies, and exception details. The launch command disables redundant Uvicorn access logs, which can include query strings. Server and library exception logs have separate behavior.

Correlation applies to responses sent through this ASGI application. Protocol errors generated before the application receives a request, and disconnected clients, can prevent clients from receiving a correlation header.

## Query contract

`QueryRequest` accepts a JSON object with one required field, `transaction_id`. It must be a string of 1 to 64 characters and contain at least one non-whitespace character. Additional properties are rejected. Lookup uses the supplied string as-is.

`QueryResponse` returns `transaction_id`, `protocol`, `partner`, `status`, and `error_code`. The status is `SUCCESS` or `FAILED`. The response always includes `error_code`, which is a string or JSON `null`.

| Query condition | HTTP response |
| --- | --- |
| `{"transaction_id": "TXN001"}` | `200` with status `FAILED` and error code `MDN_TIMEOUT` |
| `{"transaction_id": "TXN002"}` | `200` with status `SUCCESS` and error code `null` |
| Missing or invalid key on a parseable request | `401` with `{"detail": "Invalid or missing API key"}` and `WWW-Authenticate: APIKey` |
| `{"transaction_id": "txn001"}` | `404` with `{"detail": "Transaction not found"}` |
| `{}` or `{"transaction_id": 123}` | `422` with a structured validation error |
| Any body over 4096 bytes | `413` with `{"detail": "Request body exceeds 4096 bytes"}` |
| Authenticated, valid request blocked by either quota | `429` with `{"detail": "Rate limit exceeded"}` and `Retry-After` |
| Valid request when the backend execution deadline expires | `503` with `{"detail": "Backend execution timed out"}` |
| Unexpected backend or application failure | `500` with `{"detail": "Internal server error"}` |

T02 replaces the manual field check with Pydantic validation. FastAPI returns a structured `detail` list for HTTP `422`, including malformed JSON. HTTP `404` and `413` use a string `detail`.

The application counts the actual body bytes received for `POST /query` before parsing JSON. A 4096-byte body can still pass through to validation. The byte limit is separate from the transaction ID character limit. It protects application parsing and buffering. Transport-level denial-of-service protection remains outside this experiment.

## Async execution and deadline

After authentication and validation, the async handler checks rate-limit admission and then awaits the backend directly inside `asyncio.timeout()`. Response-model validation and serialization follow after the backend call. The awaitable boundary supports cooperative waits and cancellation. The in-memory dictionary lookup has the same computational cost.

The deadline covers backend execution only. Connection setup, body transmission and buffering, request validation, limiter lock acquisition and admission, response serialization, and response transmission are outside it. An expired application deadline returns `503` without `Retry-After`. An unrelated backend `TimeoutError` and response-model validation failures return a sanitized `500`. Each admitted query starts at most one backend operation. The service performs no automatic retries.

When the deadline expires at an await point, cancellation runs through the backend in the request task. Cleanup can take additional time. Non-cooperative work can prevent timely cancellation. The deadline cannot forcibly stop synchronous or remote execution and provides no unconditional wall-clock response guarantee. Slow body transmission and concurrent request admission are outside this control.

## Rate limiting

The limiter keeps one deque per known consumer and one shared deque for all admissions. Each timestamp lives for one full window and expires when its age reaches the configured duration. Timestamps expire individually, so there is no fixed reset boundary. One `asyncio.Lock` covers the monotonic time sample, removal of expired entries, both checks, and the decision. The limiter appends to both deques only when both limits permit admission. It releases the lock before backend execution.

A deque append or individual removal takes constant time. One admission attempt can remove multiple expired entries. Amortized maintenance is constant time per recorded timestamp in each relevant deque. The combined storage bound is two consumer limits plus the global limit.

A rejection returns `429` immediately. It consumes no quota and starts no backend work. `Retry-After` is the longest wait across the blocking windows, rounded up to whole seconds with a minimum of one. It estimates when quota becomes available. Other arrivals can take that quota. The response gets the usual `X-Request-ID` and one completion log with the authenticated consumer and status `429`.

Quota measures admissions. Successful lookups, valid lookup misses, backend failures, response-validation failures, timeouts, and cancellation after admission all consume a slot. Authentication failures, invalid or oversized bodies, documentation, unmatched routes, rate-limit rejections, and cancellation before admission do not consume a slot.

Use one Uvicorn worker. Quota is in memory and resets on restart. Each worker or application instance would enforce its own quota independently. The lock coordinates tasks on one event loop and provides no coordination across processes or machines. An allowed burst can execute concurrently. This control does not cap in-flight work, connections, or CPU use. Parsing and authentication happen before admission, so the limiter does not protect those resources against floods, slow bodies, or credential guessing.

### Manual quota verification

Keep both credentials configured. Set a shorter test window and start the server with the Uvicorn command above.

```powershell
$env:QUERY_RATE_LIMIT_PER_CONSUMER = "5"
$env:QUERY_RATE_LIMIT_GLOBAL = "8"
$env:QUERY_RATE_LIMIT_WINDOW_SECONDS = "20"
Remove-Item Env:QUERY_SIMULATION_MODE, Env:QUERY_SIMULATION_DELAY_SECONDS, Env:QUERY_TIMEOUT_SECONDS -ErrorAction SilentlyContinue
```

Send authenticated `TXN001` queries within one window. From fresh state, consumer A's first five requests return `200` and its sixth returns `429`. Restart for the global experiment. Send five as A and four as B. The first eight return `200` and the ninth returns `429`, even though B still has consumer quota. Match its response ID to the `consumer-b` completion log.

To verify expiration, keep that server running, wait the reported `Retry-After` seconds without sending other queries, and retry as B. To verify accounting separately, restart with limits `2` and `10`. Send a valid body without a key, an authenticated numeric ID, an authenticated unknown ID, then two known IDs. Expect `401`, `422`, `404`, `200`, and `429`.

Stop the server and clear the rate overrides to restore defaults. Keep the API keys configured and restart in normal mode.

```powershell
Remove-Item Env:QUERY_RATE_LIMIT_PER_CONSUMER, Env:QUERY_RATE_LIMIT_GLOBAL, Env:QUERY_RATE_LIMIT_WINDOW_SECONDS -ErrorAction SilentlyContinue
```

## Local simulation

Delay mode waits cooperatively before lookup, and error mode raises a synthetic exception. These startup settings stay outside the public API contract.

Choose one PowerShell configuration and start the server with the Uvicorn command above. Stop the server before changing modes. In Swagger UI, authorize and send `{"transaction_id":"TXN001"}` to `POST /query`. Check that the request ID and status match the completion log in each mode.

```powershell
# Normal lookup returns 200.
$env:QUERY_SIMULATION_MODE = "normal"
$env:QUERY_TIMEOUT_SECONDS = "5"

# Delay longer than the deadline returns 503.
$env:QUERY_SIMULATION_MODE = "delay"
$env:QUERY_SIMULATION_DELAY_SECONDS = "3"
$env:QUERY_TIMEOUT_SECONDS = "1"

# Synthetic failure returns 500 with a generic message.
$env:QUERY_SIMULATION_MODE = "error"
```

Stop the server, clear the overrides, and restart to restore the default lookup.

```powershell
Remove-Item Env:QUERY_SIMULATION_MODE, Env:QUERY_SIMULATION_DELAY_SECONDS, Env:QUERY_TIMEOUT_SECONDS -ErrorAction SilentlyContinue
```

## Design decisions and trade-offs

| Context | Selected approach and reason | Alternative and trade-off |
| --- | --- | --- |
| Read-only experimental query | `POST` with a typed JSON body exercises an explicit input contract. The lookup leaves data unchanged. | A `GET` with a path or query parameter is conventional for simple lookup and better suited to standard HTTP caching. |
| Boundary validation | Strict Pydantic request fields reject coercion and extras. The response model catches incompatible backend data. | Untyped dictionaries reduce schema code but shift errors to callers or execution. Validation adds per-request work. |
| Body buffering | Count actual ASGI body bytes before parsing so missing or inaccurate length headers cannot bypass the 4096-byte limit. | A proxy can reject traffic earlier. Application enforcement still depends on bytes reaching ASGI and does not bound transmission time. |
| Cooperative backend execution | Await the backend directly so simulated waits can overlap and be cancelled. | Synchronous lookup is sufficient for the dictionary itself. Async provides no CPU speedup and cannot preempt blocking work. |
| Deadline and cancellation | Use a backend-scoped `asyncio.timeout()` with cooperative cancellation and cleanup. | An end-to-end budget would also cover other stages. Here, cancellation and cleanup depend on the backend yielding. |
| Errors and retries | Sanitize unexpected failures and make one backend attempt to avoid leaking internals or amplifying load. | Detailed client diagnostics or automatic retries can aid recovery when paired with redaction, retry budgets, and an idempotency policy. |
| Shared keys and identity | Validate two startup-configured keys and resolve them to stable logical consumers for quota and logs. | Managed user or workload identity provides finer attribution and rotation. Both lab consumers have identical access. |
| Request IDs and placement | Generate UUIDs on the server and place correlation outside FastAPI's exception stack so generated `500` responses are included. | Client IDs can help upstream correlation but require a trust policy. Inner middleware alone misses some framework responses. |
| Completion logging | Emit one structured record from the response status and request state. This correlates outcomes without logging keys or bodies. | Server access logs or distributed traces provide different coverage. These records only observe work inside ASGI, and high-frequency probes may need a separate logging-volume policy. |
| Two admission policies | Exact sliding timestamps under one lock avoid fixed-window resets and partial consumer/global charges. | Fixed counters use less state and allow boundary bursts. Exact expiry can remove multiple timestamps in one attempt. |
| Quota storage | Process-local deques fit the single-worker lab and avoid a remote coordination dependency. | Shared durable storage would coordinate replicas. Local history clears on restart, and its lock coordinates one event loop. |
| Operational probes | Separate responsiveness from the availability of the required store, using lightweight checks. | A combined or full transaction probe conflates failure modes and adds load. The minimal predicate offers limited readiness assurance. |

## Production-readiness gaps

This is a local learning service. Production requirements would determine which controls to add:

- **Transport and identity.** HTTPS, managed secrets and rotation, stronger identity, and authorization for users or tenants where needed.
- **Availability and scale.** Load balancing, coordinated quota across instances, durable dependencies, and separate connection, concurrency, and backpressure controls.
- **Resilience.** Dependency-specific timeouts, deadline propagation, retry budgets, idempotency, and circuit breaking where failure patterns warrant it.
- **Observability.** Centralized logs, metrics, tracing, service-level indicators, and alerting. Probe frequency and log volume need their own policy.
- **Deployment and security.** Reproducible builds and deployment, dependency and vulnerability management, network protections for floods and slow bodies, authentication-abuse controls, and explicit network exposure and access restrictions for probes.

## Verification

Run the automated tests from `05-fastapi-service-boundaries/`. FastAPI's TestClient exercises the application in-process.

```shell
python -m pytest tests -v
```

The tests configure isolated, synthetic credentials. For a manual check, submit `{"transaction_id":"TXN001"}` without a key and again with an invalid key. Both responses should be `401` with distinct request IDs and null consumer IDs in the logs. Authorize as each configured consumer in turn. Each should receive `200` and the original record. Verify the log's consumer and request ID against each response. With a valid key, send `TXN999` for `404` and a numeric ID for `422`.

The suite also exercises split bodies and missing or understated `Content-Length` at the ASGI boundary. Those cases test the application independently of Uvicorn's HTTP framing rules.

The relocated suite passed all **134 tests**. It covers the query response contracts, both probe success contracts, readiness `503` for an unavailable store, sanitized readiness `500`, and matching request IDs and logs. Cancellation checks distinguish cancellation before admission from cancellation after admission and verify timeout cleanup. The two contention cases admitted 5 of 20 requests under the consumer limit and 8 of 20 under the global limit. Event-based checks observed overlapping query waits and successful probes while an authenticated query was still waiting.

T06 live Uvicorn verification matched 20 loopback responses to their completion logs. Liveness and readiness remained `200` during consumer and global quota exhaustion, and queries still returned `429` after the probes. Unavailable readiness was exercised in-process. These checks cover the single-process implementation and collect no load, throughput, or CPU parallelism measurements.

After relocation, the generated OpenAPI document matched the pre-move baseline. Live verification from the new working directory matched 13 loopback responses to their completion logs. The operational and documentation routes returned `200`, and query checks verified `200`, `401`, `404`, `422`, and `429`.

Verified with Python 3.12.4, FastAPI 0.165.0, Pydantic 2.14.3, Uvicorn 0.54.0, pytest 9.2.0, and HTTPX 0.28.1. The environment also used Starlette 1.10.0 and AnyIO 4.15.1.

