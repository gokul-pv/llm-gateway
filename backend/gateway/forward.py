"""One call from start to end. Everything up to the reservation is free of charge.

1. Check the gateway key.      4. Reserve the most it can cost, if the key is paid.
2. Read the request once.      5. Send it, and pass the answer back.
3. Find the key and price.     6. Settle with the real cost.
"""

import asyncio
import contextlib
import json
import logging
import time
from collections import Counter
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

import asyncpg
import httpx2
from cryptography.exceptions import InvalidTag
from pydantic import (
    BaseModel,
    SecretStr,
    ValidationError,
    ValidatorFunctionWrapHandler,
    WrapValidator,
)
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.types import Message, Receive, Scope, Send

from backend.gateway import limits
from backend.gateway.calls import CALLER_LEFT, Call, Usage, read_limits
from backend.gateway.errors import Refusal, error_body, log_without_text, our_mistake
from backend.gateway.ledger import DATABASE_LIMIT, App, Price, Rates
from backend.gateway.provider_errors import is_the_providers_problem, provider_refusal
from backend.gateway.providers import PROVIDERS
from backend.gateway.request import ChatRequest, read_body, read_request
from backend.gateway.watch import Cause, Watch
from backend.shared.keys import hash_gateway_key, open_provider_key

log = logging.getLogger(__name__)

KEEP_ALIVE = {"type": "http.response.body", "body": b": waiting\n\n", "more_body": True}

# No connection, so the provider got nothing and cannot bill anything.
NOT_SENT = (httpx2.ConnectError, httpx2.ConnectTimeout)

FIND_APP = """
SELECT id, workspace_id FROM gateway_keys WHERE key_hash = $1 AND cancelled_at IS NULL
"""

FIND_ROUTE = """
SELECT k.id, k.encrypted_key, k.free,
    coalesce(p.input_nanos_per_million, o.input_nanos_per_million) AS input,
    coalesce(p.output_nanos_per_million, o.output_nanos_per_million),
    p.cached_nanos_per_million, p.written_nanos_per_million, coalesce(p.above_tokens, 0)
FROM provider_keys k LEFT JOIN current_prices p ON p.provider = k.provider AND p.model = $3
    LEFT JOIN current_own_prices o
        ON o.workspace_id = k.workspace_id AND o.provider = k.provider AND o.model = $3
WHERE k.workspace_id = $1 AND k.provider = $2 AND k.encrypted_key IS NOT NULL
ORDER BY p.above_tokens
"""


FIND_BACKUP = "SELECT backup FROM current_fallbacks WHERE workspace_id = $1 AND model = $2"


def or_nothing(value: object, check: ValidatorFunctionWrapHandler) -> object:
    try:
        return check(value)
    except ValidationError:
        return None


class Answer(BaseModel):
    """The parts we read from a provider's answer, or from one piece of a stream."""

    choices: list | None = None
    # With numbers that cannot be right the cost stays unknown, so the call is charged in full.
    usage: Annotated[Usage | None, WrapValidator(or_nothing)] = None
    error: object = None

    @property
    def failed(self) -> bool:
        """Some providers report an error inside a 200 answer, OpenRouter also inside a choice:
        https://openrouter.ai/docs/api/reference/errors-and-debugging (checked 2026-12-29)."""
        inside = (choice.get("error") for choice in self.choices or [] if isinstance(choice, dict))
        return bool(self.error or any(inside))


def read_answer(data: bytes) -> Answer:
    """What failed never goes to the app, because its text can contain the key. That includes
    everything that we do not understand."""
    try:
        return Answer.model_validate_json(data)
    except ValidationError:
        return Answer(error="not an answer")


@contextlib.asynccontextmanager
async def needs_database() -> AsyncIterator[None]:
    """If the database does not answer we cannot check the cap, so we refuse."""
    try:
        async with asyncio.timeout(DATABASE_LIMIT):
            yield
    except Exception as problem:
        log.error("database unavailable: %s", type(problem).__name__)
        message = "The gateway cannot check the spending cap right now. Please try again."
        raise Refusal(503, "database_unavailable", message) from None


async def find_app(pool: asyncpg.Pool, request: Request) -> App:
    scheme, _, key = request.headers.get("authorization", "").partition(" ")
    found = None
    if scheme.lower() == "bearer" and key:
        async with needs_database():
            found = await pool.fetchrow(FIND_APP, hash_gateway_key(key))
    if not found:
        raise Refusal(401, "invalid_api_key", "This gateway key is missing or not valid.")
    return App(found["id"], found["workspace_id"])


async def find_route(
    request: Request, workspace: UUID, name: str
) -> tuple[UUID, SecretStr, Price | None]:
    """The stored key for this model, and the model's price. None: the key is marked free."""
    provider, _, model = name.partition("/")
    if provider not in PROVIDERS or not model:
        message = "Write the model as provider/model. Known providers: " + ", ".join(PROVIDERS)
        raise Refusal(404, "model_not_found", message)
    async with needs_database():
        rows = await request.app.state.pool.fetch(FIND_ROUTE, workspace, provider, model)
    if not rows:
        raise Refusal(404, "provider_key_missing", f"There is no stored key for {provider}.")
    row = rows[0]  # the others differ only in the price for longer requests
    if not row["free"] and row["input"] is None:
        message = (
            f"We have no price for this model of {provider}, so its cost cannot be limited. Enter "
            "its price, or use a key that is marked free."
        )
        raise Refusal(400, "model_without_price", message)
    try:
        key = open_provider_key(
            request.app.state.private_key, workspace, provider, row["encrypted_key"]
        )
    except InvalidTag:
        log.error("provider key %s does not open", row["id"])
        message = "The stored provider key cannot be read. Please add it again."
        raise Refusal(424, "provider_key_unreadable", message) from None
    if row["free"]:
        return row["id"], key, None
    return row["id"], key, Price(tuple(Rates(*each[3:]) for each in rows))


class Completions:
    """Not a plain function, because a call is open until the last piece of its answer is sent."""

    def __init__(self) -> None:
        self.open: Counter[UUID] = Counter()  # for each customer

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        began = time.monotonic()
        request = Request(scope, receive)
        with request.app.state.watcher.follow(began) as watch:
            await self.complete(request, began, watch, send)

    async def complete(self, request: Request, began: float, watch: Watch, send: Send) -> None:
        app = await find_app(request.app.state.pool, request)
        call = Call(request.app.state.ledger, app, began, watch)
        self.open[app.workspace] += 1
        try:
            answer = await answer_to(request, call, self.open[app.workspace])
            await answer(request.scope, request.receive, send)
        finally:
            self.open[app.workspace] -= 1
            if not self.open[app.workspace]:
                del self.open[app.workspace]


async def answer_to(request: Request, call: Call, open_calls: int) -> Response:
    """Every call of a known app gets a record, however it ends."""
    try:
        if open_calls > limits.OPEN_CALLS:
            message = f"You have {limits.OPEN_CALLS} calls running already. Please try again soon."
            raise Refusal(429, "too_many_open_calls", message)
        return await forward(request, call)
    except Refusal as refusal:
        if refusal.code != "database_unavailable":  # then we cannot write this down either
            await call.refused(refusal.status)
        raise
    except Exception:
        await call.refused(500)
        raise


async def forward(request: Request, call: Call) -> Response:
    kind = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if kind != "application/json":
        raise Refusal(415, "unsupported_media_type", "Send JSON: Content-Type: application/json")
    with call.watch.waiting():  # for the caller
        body = await read_body(request)
    asked = read_request(body)
    try:
        return await attempt(request, call, asked, asked.model)
    except Refusal as refusal:
        # If the app has left, nobody waits for a second answer, and it could cost money.
        if is_the_providers_problem(refusal) and not await request.is_disconnected():
            if answer := await use_backup(request, call, asked, refusal):
                return answer
        raise


async def use_backup(
    request: Request, first: Call, asked: ChatRequest, refusal: Refusal
) -> Response | None:
    """The one other provider that the user chose for this model. None: there is none, or it did not
    help. Then the app gets the first error, because the first model is the one it asked for."""
    backup = None
    try:
        async with needs_database():
            backup = await request.app.state.pool.fetchval(
                FIND_BACKUP, first.app.workspace, asked.model
            )
        if backup:
            first.watch.backup()
            second = Call(first.ledger, first.app, first.began, first.watch, backup_of=first.id)
            return await attempt(request, second, asked, backup)
    except Refusal as problem:
        if backup:
            refusal.add(f"The backup {backup} did not help: {problem}")
    return None


async def attempt(request: Request, call: Call, asked: ChatRequest, name: str) -> Response:
    """Send the call to one provider. Every way out settles what it reserved."""
    state = request.app.state
    provider, _, model = name.partition("/")
    call.provider = provider if provider in PROVIDERS else None
    key_id, key, price = await find_route(request, call.app.workspace, name)
    call.model = model
    speaks = PROVIDERS[provider]
    body = speaks.request(asked, model, price)

    # Outside needs_database: this can refuse the request itself.
    most_input = speaks.most_input(asked, body)
    call.watch.step("reserve")
    async with needs_database():
        if price:
            most_cost = price.most(most_input, asked.max_output)
            started = await call.reserve(key_id, price, most_cost)
        else:
            started = await call.start_free(key_id)
    if not started and not price:
        message = "The provider key was changed at this moment. Please try again."
        raise Refusal(409, "provider_key_changed", message)
    if not started:
        message = "This call could go over the spending cap, so it was not sent."
        raise Refusal(402, "spending_cap_reached", message)

    headers = speaks.login(key.get_secret_value()) | {"Content-Type": "application/json"}
    url = speaks.address + speaks.path(model, bool(asked.stream))
    who = {"X-Gateway-Model": name}  # after a switch it is not the model that the app asked for
    read = None
    failed = False
    call.watch.step("forward", provider)
    try:
        sent = state.client.build_request("POST", url, content=body, headers=headers)
        with call.watch.waiting():
            answer = await state.client.send(sent, stream=True)
        call.limits = read_limits(answer.headers)
        if answer.status_code == 200 and asked.stream:
            pieces = call.watch.pieces(event_data(answer))
            events = await begin(answer, speaks.events(pieces, model))
            if events:
                return Relay(answer, call, events, asked.show_usage, who)
            content, failed = b"", True
        else:
            try:
                with call.watch.waiting():
                    content = await answer.aread()
            finally:
                await answer.aclose()
            if answer.status_code == 200:
                content = speaks.answer(content, model)
                read = read_answer(content)
                failed = read.failed or read.choices is None
    except httpx2.PoolTimeout:
        # Our limit and not the provider's fault. A backup would wait for the same connections, so
        # the code does not begin with "provider_", and no backup is tried.
        log.warning("all connections to providers are in use")
        await call.settle(503, None, not_billed=True)
        message = (
            "The gateway has too many open calls right now. Nothing was sent to the provider, so "
            "this call costs nothing. Please try again."
        )
        raise Refusal(503, "gateway_busy", message) from None
    except httpx2.TimeoutException as problem:
        await call.settle(504, None, not_billed=isinstance(problem, NOT_SENT))
        raise Refusal(504, "provider_timeout", f"{provider} did not answer in time.") from None
    except httpx2.HTTPError as problem:
        # Only the type: the text of some errors contains the header with the key.
        log.warning("%s failed: %s", provider, type(problem).__name__)
        await call.settle(502, None, not_billed=isinstance(problem, NOT_SENT))
        raise Refusal(502, "provider_failed", f"The connection to {provider} failed.") from None
    except BaseException as problem:
        await call.settle(500, None)
        if not isinstance(problem, Exception):
            raise  # the program is stopping
        log_without_text(problem)
        raise our_mistake() from None

    refusal = None
    if failed:
        refusal = Refusal(502, "provider_failed", f"{provider} did not give a proper answer.")
    if answer.status_code != 200:
        refusal = provider_refusal(provider, answer, content)
    # With a key that the provider does not know, there is nobody whom it could bill.
    not_billed = answer.status_code == 401 or (
        answer.status_code >= 400 and speaks.refusals_are_free
    )
    status = refusal.status if refusal else 200
    await call.settle(status, read.usage if read else None, not_billed)
    if refusal:
        raise refusal
    call.watch.ready()
    return Response(content, media_type="application/json", headers=who)


async def begin(
    answer: httpx2.Response, events: AsyncIterator[bytes]
) -> AsyncIterator[bytes] | None:
    """Wait for the first piece of a stream. None: it failed before that.

    Then the app can still get a proper error. But we wait only as long as we may be silent: after
    that the stream begins, with the lines that keep it open.
    """
    first = asyncio.ensure_future(anext(events, None))
    try:
        await asyncio.wait({first}, timeout=limits.KEEP_ALIVE_SECONDS)
        if first.done():
            data = first.result()
            if data is None or (data not in (b"", b"[DONE]") and read_answer(data).failed):
                await answer.aclose()
                return None
    except BaseException:
        first.cancel()
        await answer.aclose()
        raise

    async def all_events() -> AsyncIterator[bytes]:
        data = await first
        if data is not None:  # an empty line is not the end
            yield data
            async for data in events:
                yield data

    return all_events()


async def lines(answer: httpx2.Response) -> AsyncIterator[bytes]:
    """Split only where the format says so.

    The client's own aiter_lines also splits at rare characters such as U+2028, which may
    stand inside an event.
    """
    rest = b""
    async for part in answer.aiter_bytes():
        *whole, rest = (rest + part).split(b"\n")
        for line in whole:
            yield line.removesuffix(b"\r")
    if rest:
        yield rest


async def event_data(answer: httpx2.Response) -> AsyncIterator[bytes]:
    async for line in lines(answer):
        if line.startswith(b"data:"):
            yield line.removeprefix(b"data:").strip()


class Relay(StreamingResponse):
    """Passes a stream on. However it ends, the provider call is closed and settled."""

    def __init__(
        self,
        answer: httpx2.Response,
        call: Call,
        events: AsyncIterator[bytes],  # already in OpenAI's format
        show_usage: bool,
        headers: dict[str, str],
    ):
        super().__init__(self.passed_on(events), media_type="text/event-stream", headers=headers)
        self.answer = answer
        self.call = call
        self.show_usage = show_usage
        self.usage: Usage | None = None
        self.finished = False
        self.status = CALLER_LEFT  # unless the stream comes to an end
        self.cause: Cause = "caller"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        sending = asyncio.Lock()  # an event and the line of keep_alive take turns
        last_sent = time.monotonic()

        async def send_in_time(message: Message) -> None:
            nonlocal last_sent
            if not message.get("more_body", True):
                quiet.cancel()  # nothing may follow the end
            async with sending, asyncio.timeout(limits.CALLER_SECONDS):
                await send(message)
            last_sent = time.monotonic()

        async def keep_alive() -> None:
            """A line that every reader of such a stream ignores, so that no proxy between the
            app and us takes a thinking model for a dead connection."""
            with contextlib.suppress(OSError, TimeoutError):  # the caller has left or is stuck
                while True:
                    silent = time.monotonic() - last_sent
                    if silent < limits.KEEP_ALIVE_SECONDS:
                        await asyncio.sleep(limits.KEEP_ALIVE_SECONDS - silent)
                    else:
                        await send_in_time(KEEP_ALIVE)

        self.call.watch.stream_began()
        quiet = asyncio.create_task(keep_alive())
        try:
            await super().__call__(scope, receive, send_in_time)
        except TimeoutError:
            # The server closes the connection, because the answer has no proper end.
            log.warning("a caller stopped reading its stream")
        finally:
            quiet.cancel()
            self.call.watch.stream_ended(self.cause)
            # A count from an unfinished stream can be too low, so we do not trust it.
            try:
                await self.call.settle(self.status, self.usage if self.finished else None)
            finally:
                await self.answer.aclose()

    async def passed_on(self, events: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
        broke: Cause = "provider"
        try:
            async for data in events:
                if data == b"[DONE]":
                    self.finished = True
                    self.status = 200
                    self.cause = "none"
                elif data:
                    piece = read_answer(data)
                    if piece.failed:
                        break  # our own error follows
                    self.usage = piece.usage or self.usage
                    if piece.choices is None:
                        continue  # not a piece of an answer, and its text can contain the key
                    if piece.usage and not piece.choices and not self.show_usage:
                        continue  # the app did not ask for it and may not expect it
                if not self.call.answered:
                    self.call.answered = time.monotonic()
                    self.call.watch.ready()
                yield b"data: " + data + b"\n\n"
        except httpx2.HTTPError as problem:
            log.warning("a stream broke: %s", type(problem).__name__)
        except Exception as problem:
            log_without_text(problem)
            broke = "gateway"
        if not self.finished:
            self.status = 502
            self.cause = broke
            # No [DONE]: a cut answer must not look complete.
            message = "The provider stopped before the answer was complete."
            error = error_body("api_error", "provider_failed", message)
            yield b"data: " + json.dumps(error).encode() + b"\n\n"
