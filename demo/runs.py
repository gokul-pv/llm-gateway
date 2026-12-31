"""The real runs behind the video: the real gateway and page, with pretend providers and GitHub.

Each one saves what it saw as a small JSON file. The scenes show numbers from such files only.
"""

import asyncio
import json
import platform
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import httpx2
from playwright.sync_api import Browser, Locator, ViewportSize

from backend.tests.customer import add_customer, budget, gateway_settings
from backend.tests.database import check_books, new_user, prepare
from backend.tests.test_browser import Person
from backend.tests.test_failover import FIRST, SECOND, User
from backend.tests.test_login import running_control, settings
from backend.tests.test_provider_keys import Both
from experiments.common.processes import (
    free_port,
    get_json,
    new_database,
    running_app,
    start_app,
    stop,
)

LOGO = Path(__file__).parents[1] / "frontend/public/favicon.svg"
RESULTS = Path(__file__).parent / "results"
GATEWAY = "backend.tests.pretend_gateway:app"
PROVIDER = "backend.tests.pretend_provider:app"
CALLS = 40
CAP = 10_000_000  # one cent, in nano-dollars
# The part of the picture above the captions, at half size: so the text is twice as large.
PAGE: ViewportSize = {"width": 960, "height": 450}


def save(name: str, found: dict) -> None:
    about = {
        "measured": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": platform.platform(),
        "provider": "pretend provider",
    }
    (RESULTS / f"{name}.json").write_text(json.dumps(about | found, indent=1) + "\n")


def run_cap(server: str) -> None:
    """40 calls start together. The cap is one cent, and the provider keeps its own bill."""
    with (
        new_user(server) as user,
        new_database(server) as database,
        running_app(PROVIDER) as provider,
    ):
        ours = prepare(database, user)
        customer = add_customer(database, CAP)
        # Four processes, because a lock inside one process would prove nothing.
        with running_app(GATEWAY, workers=4, **gateway_settings(ours, provider)) as gateway:
            calls = asyncio.run(together(gateway, customer.gateway_key))
            deadline = time.monotonic() + 5
            while (books := budget(database, customer))["reserved_nanos"]:
                if time.monotonic() > deadline:
                    raise RuntimeError("a reservation was never settled")
                time.sleep(0.05)
        check_books(database)
        bill = get_json(f"{provider}/bill")
    statuses = [call["status"] for call in calls]
    answered, refused = statuses.count(200), statuses.count(402)
    if answered + refused != CALLS or answered != bill["calls"]:
        raise RuntimeError(f"unexpected answers: {statuses}, billed: {bill}")
    found = {"sent": CALLS, "answered": answered, "refused": refused, "gateway_processes": 4}
    money = {"cap_nanos": CAP, "bill_nanos": bill["nanos"], "spent_nanos": books["spent_nanos"]}
    save("cap", found | money | {"calls": calls})


async def together(gateway: str, key: str) -> list[dict]:
    body = {
        "model": "openai/m",
        "messages": [{"role": "user", "content": "word " * 200}],
        "max_tokens": 1000,
    }
    began = time.perf_counter()

    def now() -> float:
        return round((time.perf_counter() - began) * 1000, 1)

    async def call(client: httpx2.AsyncClient) -> dict:
        start = now()
        answer = await client.post(
            f"{gateway}/v1/chat/completions",
            json=body,
            headers={"Authorization": f"Bearer {key}"},
        )
        return {"start_ms": start, "end_ms": now(), "status": answer.status_code}

    async with httpx2.AsyncClient(timeout=60) as client:
        return await asyncio.gather(*[call(client) for _ in range(CALLS)])


def run_backup(server: str) -> None:
    """Three calls, then the first provider is switched off, then three more."""
    with (
        new_user(server) as user,
        new_database(server) as database,
        running_app("backend.tests.pretend_github:app") as github,
        running_control(database, user, github) as control,
        running_app(PROVIDER) as provider,
    ):
        port = free_port()
        first = start_app(PROVIDER, port)
        more = {"PRETEND_DOWN": json.dumps({"openai": f"http://127.0.0.1:{port}"})}
        try:
            with running_app(GATEWAY, 1, **gateway_settings(control.ours, provider), **more) as url:
                for name in ("openai", "groq", "wandb", "nvidia"):  # only for the prices
                    add_customer(database, 1, provider=name)
                world = Both(database, control.ours, github, control.url, url, provider)
                somebody = User(world)
                somebody.choose(FIRST, SECOND)
                calls = []
                for number in range(6):
                    if number == 3:
                        stop(first)
                    began = time.perf_counter()
                    answer = somebody.call(FIRST)
                    took = round((time.perf_counter() - began) * 1000, 1)
                    by = {FIRST: "first", SECOND: "backup"}.get(
                        answer.headers.get("x-gateway-model", "")
                    )
                    calls.append({"status": answer.status_code, "by": by, "ms": took})
                columns = ("provider", "status", "charged_nanos")
                tries = [{name: row[name] for name in columns} for row in somebody.tries()]
        finally:
            stop(first)
        check_books(database)
    answered = [call["status"] for call in calls].count(200)
    found = {"sent": 6, "answered": answered, "off_after": 3}
    save("backup", found | {"calls": calls, "tries": tries})


class Recorder:
    """A picture after each step, so that the text stays sharp. Each belongs to one caption."""

    def __init__(self, person: Person, folder: Path):
        self.person, self.folder, self.part = person, folder, 0
        self.shots: list[dict] = []
        self.at = (0.5, 0.5)

    def shot(self, hold: float = 1) -> None:
        name = f"{len(self.shots):03}.png"
        self.person.page.screenshot(path=self.folder / name)
        x, y = self.at
        self.shots.append({"file": name, "part": self.part, "hold": hold, "x": x, "y": y})

    def point(self, target: Locator) -> None:
        target.scroll_into_view_if_needed()
        box = target.bounding_box()
        if not box:
            raise RuntimeError(f"not on the page: {target}")
        x = box["x"] + box["width"] * 0.92  # beside the text
        self.at = (x / PAGE["width"], (box["y"] + box["height"] / 2) / PAGE["height"])
        self.shot()

    def click(self, target: Locator, hold: float = 2) -> None:
        self.point(target)
        target.click()
        self.person.page.wait_for_load_state("networkidle")
        if hold:
            self.shot(hold)

    def type(self, target: Locator, text: str) -> None:
        self.click(target, 0.5)
        for at in range(0, len(text), 3):
            target.press_sequentially(text[at : at + 3])
            self.shot(0.4)


def run_page(server: str, browser: Browser, folder: Path) -> None:
    """Ann signs in, adds a key with a cap and makes an app."""
    folder.mkdir(parents=True, exist_ok=True)
    port = free_port()  # the page's address must be known before the program starts
    url = f"http://127.0.0.1:{port}"
    with (
        new_user(server) as user,
        new_database(server) as database,
        running_app("backend.tests.pretend_github:app") as github,
    ):
        with ThreadPoolExecutor(1) as thread:  # Playwright already runs an event loop in this one
            ours = thread.submit(prepare, database, user).result()
        env = settings(ours, github, url)
        env["LLM_GATEWAY_GATEWAY_URL"] = "https://gateway.example.com"
        control = start_app("backend.tests.pretend_control:app", port, 1, **env)
        context = browser.new_context(
            base_url=url,
            viewport=PAGE,
            device_scale_factor=2,
            color_scheme="light",
            reduced_motion="reduce",
            extra_http_headers={"X-Person": "ann"},
        )
        try:
            # Nothing comes from the internet: the photo of a pretend user would be a real person's.
            context.route(re.compile("^https:"), lambda route: route.fulfill(path=LOGO))
            first_steps(Recorder(Person(context.new_page(), context), folder))
        finally:
            context.close()
            stop(control)


def first_steps(film: Recorder) -> None:
    page = film.person.page
    page.goto("/")
    film.shot(3)
    film.click(page.get_by_role("link", name="Continue with GitHub"), 3)

    film.part = 1
    film.person.open("Provider keys")
    film.shot()
    form = page.get_by_role("form", name="Add a provider key")
    form.get_by_label("Provider").select_option(label="OpenAI")
    film.type(form.get_by_label("Key", exact=True), "fake-key-of-ann")

    film.part = 2
    film.click(form.get_by_label("Yes, it is a paid key"))
    film.type(form.get_by_label("Cap for each month"), "5.00")
    film.click(form.get_by_role("button", name="Add key"), 0)
    film.point(page.get_by_role("article", name="OpenAI"))
    film.shot(3)

    film.part = 3
    film.person.open("Apps")
    film.type(page.get_by_label("Name of the app"), "chatbot")
    film.click(page.get_by_role("button", name="Make key"), 3)
    film.point(page.get_by_role("button", name="Copy the key"))
    film.shot(3)
    (film.folder / "shots.json").write_text(json.dumps(film.shots))
