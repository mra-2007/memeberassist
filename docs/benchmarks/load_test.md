# Load test (Locust)

`backend/scripts/load_test.py` puts 50 concurrent signed-in users on the API and reports median
(p50) and 95th-percentile (p95) response times and the error rate. It tests the parts of the
backend that every page uses — sign-in, sessions, database reads, the audit log — **without any
AI**: it never calls `/api/chat`, `/api/voice`, uploads or the PA pre-fill, so no request reaches
Gemini, Groq, OpenRouter or a local model and no free-tier quota is spent. A tripwire in the
script raises an error if one of those paths is ever requested.

## What the 50 users do

Each user signs in once with a seeded demo login (usernames come from `/api/auth/demo-accounts`),
then repeats read-only requests with 1–3 s of think time between them.

| User type | Share | Requests (task weight) |
| --- | --- | --- |
| Member | 40 of 50 | `GET /api/auth/me` — profile, plan, refill-alert count (3) · `GET /api/health` (1) · `GET /api/auth/demo-accounts` (1) |
| Provider | 10 of 50 | `GET /api/provider/patients` (2) · `GET /api/provider/patients/{id}/eligibility` — deductible and out-of-pocket left, writes an audit row (3) · `GET /api/provider/pa` — PA request list (2) |

Members have no non-AI endpoint for claims or balances: a member gets those by asking the
assistant, which goes through the LLM and is therefore out of scope here. The provider portal's
eligibility and PA-list endpoints read the same plan, accumulator and request tables without a
model, so they stand in for "balances" and "claim list".

**Sign-in rate limit.** Sign-in is limited to 10 per minute per client address, and every user
signs in from this one machine. The limit is not weakened: the script spawns users at 0.15 per
second (9 a minute), so 50 users are signed in after about 5½ minutes. If a sign-in still gets
HTTP 429, the script waits the `Retry-After` time and retries, and reports it on its own row,
`/api/auth/login [rate limited]`, which is not counted as an error. Run for 10 minutes so the last
4½ minutes have all 50 users active.

The run exits with code 1 if more than 1 % of requests fail. The last line printed is a summary:

```
LOAD TEST SUMMARY  requests=…  rps=…  p50=… ms  p95=… ms  errors=… (…%)
```

## How to run (Windows cmd, repository root)

Window 1 — database and API (leave running):

```
git fetch origin
git checkout test/load
uv sync --all-extras --group load
uv run python manage.py db-up
uv run python manage.py db-wait
uv run python manage.py api
```

Wait about a minute after the API starts, so the local models finish loading in the background
before measuring.

Window 2 — the load test:

```
uv run locust -f backend/scripts/load_test.py --host http://127.0.0.1:8000 --headless -u 50 -r 0.15 -t 10m --only-summary
```

The demo password is read from `DEMO_PASSWORD` in `.env` by the app's own settings and is never
printed. To use another password, `set LOAD_TEST_PASSWORD=...` in window 2 first. Add
`--csv load` to also save `load_stats.csv`. The script refuses any host other than this machine
unless `LOAD_TEST_ALLOW_REMOTE=1` is set.

The run adds sign-in and eligibility rows to the audit log, as real use would. It does not seed,
migrate or delete anything.

## Results

### Laptop, Docker PostgreSQL, seeded demo database

_To be filled in from the laptop run (p50, p95, error rate, requests per second)._

### Cloud smoke run — plumbing check only, not the benchmark

15 Dec 2026, 4-core cloud container, a throwaway SQLite file with 2 synthetic members and 1
synthetic provider (the cloud cannot reach the hosts `manage.py seed` downloads from), local
models off. These numbers prove the script works end to end; they are not comparable with
PostgreSQL on the laptop.

| | Value |
| --- | --- |
| Users / spawn rate / duration | 50 / 0.15 per s / 9 min |
| Sign-ins | 50 of 50 succeeded, 0 rate-limited |
| Requests | 9,478 (17.6 per s) |
| p50 / p95 / p99 | 4 ms / 8 ms / 14 ms |
| Errors | 0 (0.00 %) |

| Endpoint | Requests | p50 (ms) | p95 (ms) |
| --- | --- | --- | --- |
| `POST /api/auth/login` | 50 | 28 | 34 |
| `GET /api/auth/me` | 4,535 | 4 | 8 |
| `GET /api/health` | 1,510 | 2 | 3 |
| `GET /api/auth/demo-accounts` | 1,485 | 4 | 7 |
| `GET /api/provider/patients` | 586 | 5 | 8 |
| `GET /api/provider/patients/{id}/eligibility` | 805 | 7 | 11 |
| `GET /api/provider/pa` | 507 | 4 | 8 |

Sign-in is the slowest request because Argon2 password hashing is deliberately expensive.
