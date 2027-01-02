"""Follows each call for telemetry: its steps as a trace, and a few numbers.

`Watch` does nothing. It is used while telemetry is off, so the code of a call never has to ask.
`Following` is the one that works. Neither gets a request, a key, a name or an error's text: what is
not here cannot leak. See docs/decisions/0025-telemetry.md.
"""

import contextlib
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import AbstractContextManager
from typing import Literal, get_args

from backend.gateway.errors import Refusal
from backend.shared.telemetry import Telemetry

# Why a call failed, or none. "gateway" is our own mistake.
Cause = Literal["none", "caller", "cap", "provider", "gateway", "database"]
Step = Literal["check", "reserve", "forward", "settle", "record"]

BY_PROVIDER = {
    "provider_failed",
    "provider_refused",
    "provider_timeout",
    "provider_key_rejected",
    "provider_credit_used_up",
}
# The target is 10 ms, so there are more steps around it.
SECONDS = (0.001, 0.0025, 0.005, 0.0075, 0.01, 0.015, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5)


def cause_of(problem: BaseException) -> Cause:
    # A stored key that does not open: a new version may have the wrong decryption key, and then its
    # check must see it.
    ours = ("internal_error", "provider_key_unreadable", "gateway_busy")
    if not isinstance(problem, Refusal) or problem.code in ours:
        return "gateway"
    if problem.code == "database_unavailable":
        return "database"
    if problem.code == "spending_cap_reached":
        return "cap"
    return "provider" if problem.code in BY_PROVIDER else "caller"


class Watch:
    def step(self, name: Step, provider: str | None = None) -> None:
        """The next step begins, and the one before is over."""

    def backup(self) -> None:
        """The steps that follow belong to the second try."""

    def waiting(self) -> AbstractContextManager[None]:
        """Around the time in which we wait for the provider, or for the caller's request."""
        return contextlib.nullcontext()

    def pieces(self, data: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
        """The same for the pieces of a stream."""
        return data

    def ready(self) -> None:
        """The app can have its answer now, or the first piece of it."""

    def stream_began(self) -> None: ...

    def stream_ended(self, cause: Cause) -> None: ...


class NotWatching:
    def follow(self, began: float) -> AbstractContextManager[Watch]:
        return contextlib.nullcontext(Watch())

    def gave_up(self, calls: int) -> None: ...


class Watcher:
    def __init__(self, telemetry: Telemetry):
        from prometheus_client import Counter, Gauge, Histogram

        self.tracer = telemetry.tracer
        to = telemetry.numbers
        self.calls = Counter("llm_gateway_calls", "Calls by how they ended", ["cause"], registry=to)
        for cause in get_args(Cause):
            self.calls.labels(cause)  # begins at 0, or the first call would not count as a change
        self.added_delay = Histogram(
            "llm_gateway_added_delay_seconds",
            "Until the answer or its first piece was ready, without waiting for others",
            buckets=SECONDS,
            registry=to,
        )
        self.reserving = Histogram(
            "llm_gateway_reserve_seconds", "To reserve money", buckets=SECONDS, registry=to
        )
        self.open_streams = Gauge("llm_gateway_open_streams", "Streams now running", registry=to)
        self.charged_in_full = Counter(
            "llm_gateway_charged_in_full",
            "Calls charged in full because they never finished",
            registry=to,
        )

    def gave_up(self, calls: int) -> None:
        self.charged_in_full.inc(calls)

    @contextlib.contextmanager
    def follow(self, began: float) -> Iterator[Watch]:
        call = Following(self, began)
        try:
            yield call
        except BaseException as problem:
            call.cause = call.cause or cause_of(problem)
            raise
        finally:
            call.finish()


class Following(Watch):
    """One call. The delay that the gateway adds is

        the time from the arrival of the call until its answer is ready for the app
        - the time spent waiting for the provider: from sending until its answer has arrived
        - the time spent waiting until the caller has sent its whole request

    For a stream, "ready" means the first piece. What comes later is as fast as the provider and the
    reader. With a backup, both tries count, and both providers' times are taken off. A call without
    an answer has no such delay: a quick refusal would make the gateway look faster than it is.
    """

    def __init__(self, watcher: Watcher, began: float):
        from opentelemetry.context import Context

        self.to = watcher
        self.began = began
        self.waited = 0.0
        self.cause: Cause | None = None
        self.name: Step | None = None
        self.step_began = began
        # An empty context: a trace never continues one that the caller names. See decision 25.
        self.whole = watcher.tracer.start_span("call", Context())
        self.parent = self.whole
        self.now = self.whole
        self.step("check")

    def step(self, name: Step, provider: str | None = None) -> None:
        from opentelemetry.trace import set_span_in_context

        self.end_step()
        self.name, self.step_began = name, time.monotonic()
        attributes = {"provider": provider} if provider else None
        self.now = self.to.tracer.start_span(
            name, set_span_in_context(self.parent), attributes=attributes
        )

    def end_step(self) -> None:
        if self.name == "reserve":
            self.to.reserving.observe(time.monotonic() - self.step_began)
        if self.name:
            self.now.end()
        self.name = None

    def backup(self) -> None:
        from opentelemetry.trace import set_span_in_context

        self.end_step()
        self.parent = self.to.tracer.start_span("backup", set_span_in_context(self.whole))
        self.step("check")

    @contextlib.contextmanager
    def waiting(self) -> Iterator[None]:
        since = time.monotonic()
        try:
            yield
        finally:
            self.waited += time.monotonic() - since

    async def pieces(self, data: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
        while True:
            with self.waiting():
                piece = await anext(data, None)
            if piece is None:
                return
            yield piece

    def ready(self) -> None:
        self.cause = "none"  # for a stream, stream_ended has the last word
        self.to.added_delay.observe(time.monotonic() - self.began - self.waited)
        if self.name == "settle":  # a whole answer; sending it to the app is no step of ours
            self.end_step()

    def stream_began(self) -> None:
        self.to.open_streams.inc()

    def stream_ended(self, cause: Cause) -> None:
        self.to.open_streams.dec()
        self.cause = cause

    def finish(self) -> None:
        from opentelemetry.trace import StatusCode

        cause = self.cause or "none"
        self.end_step()
        if self.parent is not self.whole:
            self.parent.end()
        self.whole.set_attribute("cause", cause)
        if cause in ("provider", "gateway", "database"):
            self.whole.set_status(StatusCode.ERROR)
        self.whole.end()
        self.to.calls.labels(cause).inc()
