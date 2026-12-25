"""Rate limiting for the endpoints that answer before the caller has proved anything.

Login is the one route that has to answer before the caller has proved anything,
so it is the only place an attacker can guess at. Without a limit here a public
URL offers unlimited credential guessing against a username that was never a
secret — `admin` is the seeded account and it is named in
deploy/render/render.yaml — and every attempt spends an argon2 verification,
deliberately expensive, on the single instance the free tier runs. The same
missing limit is both the brute-force hole and the cheapest way to take the app
down, which is why the check below runs *before* the password is verified.

The per-name limit is per *account*, not per spelling. Sign-in takes a username or
an email, so every account answers to two names, and counting them separately would
give each account two budgets. A failure against a known account is therefore
charged to every name it answers to (`InvalidCredentialsError.aliases`), and a
success clears them all. The admission check still looks only at the name typed, so
it runs before any lookup: the buckets for the other names were filled at the same
moment. A name that matches no account is charged to itself alone.

The counters live in this process, not in the database or in Redis. That is
exact on the current deployment, which runs exactly one instance, and becomes
per-instance — so N times looser — the moment the service is scaled. It belongs
on the same list as the `alembic upgrade` note in the blueprint: things that are
correct only because there is one instance.

Every function here is plain and synchronous. Under a single event loop that
makes each one atomic with respect to the others — there is no await inside for
another request to interleave at — so the shared dict needs no lock.
"""
from collections import deque
from collections.abc import Iterable
from math import ceil
from time import monotonic

from fastapi import Request

from src.core.config import settings


# key -> monotonic timestamps of recent failures, oldest first. A bucket is
# trimmed to the window whenever it is read, so it never holds more entries than
# its own threshold.
_failures: dict[tuple[str, str], deque[float]] = {}

# Above this many tracked keys, _sweep starts evicting quiet buckets. A spray
# across thousands of usernames would otherwise grow this dict without bound.
_MAX_TRACKED_KEYS = 4096


def _window_seconds() -> float:
    return settings.LOGIN_THROTTLE_WINDOW_MINUTES * 60


def _user_key(name: str) -> tuple[str, str]:
    # Case-folded so that alternating capitals cannot buy a fresh budget per
    # spelling. This only ever makes the limit stricter, so it holds whether or
    # not the account lookup itself is case-sensitive — the username lookup is,
    # the email one is not. Usernames and emails share the namespace: an `@`
    # keeps them apart, and where an old username has one anyway, a shared
    # bucket only makes the limit stricter too.
    return ("user", name.strip().lower())


def _ip_key(ip: str) -> tuple[str, str]:
    return ("ip", ip)


def _refresh_key(ip: str) -> tuple[str, str]:
    """A separate namespace from `_ip_key`, deliberately.

    Sharing the login bucket would conflate two different things: spent refresh
    tokens would push an address towards a *login* lockout, so a client with a stale
    session in a background tab could lock the person out of signing in — which is
    the opposite of what a throttle is for. Same budget, its own tally.
    """
    return ("refresh-ip", ip)


def client_ip(request: Request) -> str:
    """The caller's address as well as it can be known from behind a proxy."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        # The rightmost entry is the peer our own proxy received the connection
        # from. Everything to the left of it is whatever the caller chose to
        # send and is theirs to invent — trusting that would hand an attacker a
        # fresh bucket per request. This assumes exactly one trusted hop in
        # front of the app, which is the deployment in render.yaml.
        return forwarded.rsplit(",", 1)[-1].strip()
    return request.client.host if request.client else "unknown"


def _wait_for(key: tuple[str, str], limit: int, now: float) -> float | None:
    """Seconds until `key` is under `limit` again, or None if it already is."""
    if limit <= 0:  # 0 disables this bucket entirely.
        return None
    bucket = _failures.get(key)
    if bucket is None:
        return None

    cutoff = now - _window_seconds()
    while bucket and bucket[0] <= cutoff:
        bucket.popleft()

    if len(bucket) < limit:
        return None
    # The budget reopens when the oldest failure still being counted ages out.
    return bucket[0] + _window_seconds() - now


def retry_after_seconds(name: str, ip: str) -> int | None:
    """How long this attempt must wait, or None to let it through.

    `name` is what was typed, username or email. Its bucket alone is enough: a
    failure against the account it names filled every one of its names' buckets.
    """
    now = monotonic()
    waits = [
        wait
        for wait in (
            _wait_for(
                _user_key(name), settings.LOGIN_MAX_FAILURES_PER_USERNAME, now
            ),
            _wait_for(_ip_key(ip), settings.LOGIN_MAX_FAILURES_PER_IP, now),
        )
        if wait is not None
    ]
    if not waits:
        return None
    # Never advertise 0: a client obeying `Retry-After: 0` would come straight
    # back and be turned away again.
    return max(1, ceil(max(waits)))


def refresh_retry_after_seconds(ip: str) -> int | None:
    """How long a `/refresh` or `/revoke` from this address must wait.

    These two are unauthenticated by construction — presenting the token *is* the
    authorisation — and neither had any limit at all. `/refresh` does a database
    lookup and mints an access token on success, so it is both a guessing surface
    (a refresh token is a bearer credential like any other) and a cheap way to make
    the single instance do work. By address only: there is no username to key on,
    which is also why the budget is the generous per-IP one rather than the tight
    per-username one.
    """
    wait = _wait_for(_refresh_key(ip), settings.LOGIN_MAX_FAILURES_PER_IP, monotonic())
    return None if wait is None else max(1, ceil(wait))


def record_refresh_failure(ip: str) -> None:
    """Count one refused token against the address.

    Failures only, exactly as login counts them: a client refreshing a valid session
    on a timer is not something to turn away, however often it does it.
    """
    now = monotonic()
    _sweep(now)
    _failures.setdefault(_refresh_key(ip), deque()).append(now)


def _user_keys(names: str | Iterable[str]) -> set[tuple[str, str]]:
    # A bare string is one name. It is also an Iterable[str], so without this a
    # caller passing "admin" would quietly charge "a", "d", "m"... and the name
    # itself would never fill.
    if isinstance(names, str):
        names = (names,)
    # A set, so a name given twice (typed, and again as the account's own alias) is
    # counted once rather than spending two of its budget on one attempt.
    return {_user_key(name) for name in names}


def record_failure(names: str | Iterable[str], ip: str) -> None:
    """Count one wrong password against each name and once against the address.

    `names` is the name typed plus, when it matched an account, every other name
    that account answers to — see the module docstring.
    """
    now = monotonic()
    _sweep(now)
    for key in (*_user_keys(names), _ip_key(ip)):
        _failures.setdefault(key, deque()).append(now)


def clear_failures(names: str | Iterable[str]) -> None:
    """Forget an account's failures, under every name, once it signs in.

    The address bucket is deliberately left alone. Clearing it too would make a
    single valid account of no value a reset button, to be pressed between runs
    of guesses at every other account from the same address.
    """
    for key in _user_keys(names):
        _failures.pop(key, None)


def _sweep(now: float) -> None:
    """Evict buckets that have gone quiet. Only walks the dict once it is big
    enough to be worth walking — the common case is a handful of keys."""
    if len(_failures) <= _MAX_TRACKED_KEYS:
        return
    cutoff = now - _window_seconds()
    for key, bucket in list(_failures.items()):
        if not bucket or bucket[-1] <= cutoff:
            del _failures[key]


def reset() -> None:
    """Drop every counter. For tests, which share one process and would
    otherwise leak a locked-out username from one case into the next."""
    _failures.clear()
