"""Locust load test for the non-AI API: sign-in, profile, eligibility and PA lists.

    uv sync --all-extras --group load
    set LOAD_TEST_PASSWORD=<the demo password>
    uv run locust -f backend/scripts/load_test.py --host http://127.0.0.1:8000 \
        --headless -u 50 -r 0.15 -t 10m --csv docs/benchmarks/load

Full instructions and recorded results: ``docs/benchmarks/load_test.md``.

What it measures. Each simulated user signs in once with a seeded demo login,
then repeats a few read-only requests with 1-3 s of think time between them:

* member users (4 of every 5): ``/api/auth/me`` (profile, plan and refill-alert
  count), ``/api/health`` and ``/api/auth/demo-accounts``;
* provider users (1 of every 5): the linked-patient list, a patient's
  eligibility (deductible and out-of-pocket left, i.e. balances) and the prior
  authorization request list.

What it never does. It never calls ``/api/chat``, ``/api/voice``, uploads or the
PA pre-fill, so no request reaches an LLM provider or a local AI model and no
free-tier quota is spent. It refuses to run against anything but this machine
unless ``LOAD_TEST_ALLOW_REMOTE=1`` is set.

Sign-in is limited to 10 per minute per client address (``rate_limit.py``). The
script does not weaken that: a 429 is waited out for the ``Retry-After`` it
names and then retried, and is reported on its own row,
``/api/auth/login [rate limited]``, so it is not counted as an error.
"""

from __future__ import annotations

import os
import random
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from locust import HttpUser, between, events, task
from locust.env import Environment
from locust.exception import StopUser

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
#: Requests that must never be made by this script (they reach AI models).
FORBIDDEN_PATHS = ("/api/chat", "/api/voice", "/api/uploads", "/api/provider/pa/prefill")
#: How long one user keeps retrying a rate-limited sign-in before giving up.
LOGIN_GIVE_UP_SECONDS = 600
#: Error rate above which the run exits with code 1.
MAX_ERROR_RATE = 0.01

_accounts: dict[str, list[str]] = {"member": [], "provider": []}


def _demo_password() -> str:
    """The shared demo password: ``LOAD_TEST_PASSWORD``, else the app's own setting.

    The fallback reads the app settings the same way the API does; the value is
    never printed.
    """
    password = os.environ.get("LOAD_TEST_PASSWORD", "")
    if password:
        return password
    backend = Path(__file__).resolve().parents[1]
    if str(backend) not in sys.path:
        sys.path.insert(0, str(backend))
    from app.config import get_settings

    return get_settings().demo_password


@events.test_start.add_listener
def _check_target(environment: Environment, **_: Any) -> None:
    """Refuse a remote target and load the demo usernames from the API."""
    host = environment.host or ""
    if (
        urlparse(host).hostname not in LOCAL_HOSTS
        and os.environ.get("LOAD_TEST_ALLOW_REMOTE") != "1"
    ):
        raise SystemExit(f"Refusing to load-test {host!r}: only this machine is allowed.")

    import requests

    reply = requests.get(f"{host}/api/auth/demo-accounts", timeout=10)
    reply.raise_for_status()
    for account in reply.json()["accounts"]:
        if account["role"] in _accounts:
            _accounts[account["role"]].append(account["username"])
    if not _accounts["member"]:
        raise SystemExit("No demo member logins found. Is the database seeded?")


@events.request.add_listener
def _never_ai(name: str, **_: Any) -> None:
    """Fail loudly if a code change ever makes this script call an AI endpoint."""
    if name.startswith(FORBIDDEN_PATHS):
        raise RuntimeError(f"load_test.py must not call {name}")


@events.quitting.add_listener
def _summary(environment: Environment, **_: Any) -> None:
    """Print p50, p95 and error rate, and fail the run if errors pass 1 %."""
    total = environment.stats.total
    if total.num_requests == 0:
        return
    error_rate = total.num_failures / total.num_requests
    print(
        f"\nLOAD TEST SUMMARY  requests={total.num_requests}  "
        f"rps={total.total_rps:.1f}  p50={total.get_response_time_percentile(0.5):.0f} ms  "
        f"p95={total.get_response_time_percentile(0.95):.0f} ms  "
        f"errors={total.num_failures} ({error_rate:.2%})"
    )
    environment.process_exit_code = 1 if error_rate > MAX_ERROR_RATE else 0


class _SignedInUser(HttpUser):
    """A user who signs in once, then browses with think time."""

    abstract = True
    role = ""
    wait_time = between(1, 3)

    def on_start(self) -> None:
        """Sign in with a random demo login of this user's role."""
        if not _accounts[self.role]:
            raise StopUser()
        username = random.choice(_accounts[self.role])
        body = {"username": username, "password": _demo_password()}
        deadline = time.monotonic() + LOGIN_GIVE_UP_SECONDS
        while time.monotonic() < deadline:
            with self.client.post(
                "/api/auth/login", json=body, name="/api/auth/login", catch_response=True
            ) as reply:
                if reply.status_code != 429:
                    if reply.status_code != 200:
                        reply.failure(f"login failed: HTTP {reply.status_code}")
                        raise StopUser()
                    return
                # The sign-in limiter working as designed is not an error.
                reply.request_meta["name"] = "/api/auth/login [rate limited]"
                reply.success()
                wait = int(reply.headers.get("Retry-After", "5"))
            time.sleep(wait + random.uniform(0, 2))
        raise StopUser()


class MemberUser(_SignedInUser):
    """A demo member opening the app: profile, health check, sign-in page data."""

    role = "member"
    weight = 4

    @task(3)
    def profile(self) -> None:
        """Profile with plan name and refill-alert count (database reads)."""
        self.client.get("/api/auth/me")

    @task(1)
    def health(self) -> None:
        """Liveness probe."""
        self.client.get("/api/health")

    @task(1)
    def demo_accounts(self) -> None:
        """Demo login list shown on the sign-in page."""
        self.client.get("/api/auth/demo-accounts")


class ProviderUser(_SignedInUser):
    """The demo provider portal: patients, eligibility balances, PA list."""

    role = "provider"
    weight = 1
    patients: list[str]

    def on_start(self) -> None:
        """Sign in, then load the linked-patient list once."""
        super().on_start()
        reply = self.client.get("/api/provider/patients")
        self.patients = (
            [p["member_id"] for p in reply.json().get("patients", [])] if reply.ok else []
        )

    @task(2)
    def patient_list(self) -> None:
        """Linked patients."""
        self.client.get("/api/provider/patients")

    @task(3)
    def eligibility(self) -> None:
        """Deductible and out-of-pocket left for one patient (writes an audit row)."""
        if self.patients:
            member_id = random.choice(self.patients)
            self.client.get(
                f"/api/provider/patients/{member_id}/eligibility",
                name="/api/provider/patients/[id]/eligibility",
            )

    @task(2)
    def pa_list(self) -> None:
        """Prior authorization requests for linked patients."""
        self.client.get("/api/provider/pa")
