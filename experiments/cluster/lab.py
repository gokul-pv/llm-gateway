"""What the tests in the cluster share: customers, calls, the check of the cap, and the processor.

    uv run python -m experiments.cluster.lab 4 5    # at least 4 copies of the gateway, at most 5

This sends the gateway's calls to our pretend provider, and is needed once before the tests.

Needs the cluster of "make cluster". On AWS, aws/load.sh starts these programs inside the cluster.
Everything here is pretend: the keys are made for one test and open nothing outside it.
"""

import asyncio
import base64
import contextlib
import json
import os
import secrets
import subprocess
import sys
import time
import uuid
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

import aiohttp
import httpx2

from backend.shared.keys import (
    hash_gateway_key,
    new_gateway_key,
    public_key_from_text,
    seal_provider_key,
)
from experiments.cluster.provider import INPUT_NANOS, MODELS, OUTPUT_NANOS
from experiments.common.processes import ROOT

HERE = Path(__file__).parent
# Set in aws/lab.yaml. There the gateway under test is a second one, beside the product.
ON_AWS = "LAB_ON_AWS" in os.environ
SPACE = "load-test" if ON_AWS else "llm-gateway"
RESULTS = HERE / "results" / ("aws" if ON_AWS else "")
KUBECONFIG = str(Path.home() / ".kube" / "kind-llm-gateway")
PROVIDERS = ("openai", "groq")  # both are the same pretend one; the second is for backups
PLENTY = 10**15


def run(*command: str, text: str | None = None, check: bool = True) -> str:
    # Inside a cluster, kubectl finds the way by itself.
    env = os.environ if ON_AWS else os.environ | {"KUBECONFIG": KUBECONFIG}
    done = subprocess.run(command, input=text, capture_output=True, text=True, cwd=ROOT, env=env)
    if check and done.returncode:
        raise RuntimeError(f"{command[0]} {command[1:4]}: {done.stderr.strip()[-600:]}")
    return done.stdout


def kubectl(*command: str, **more) -> str:
    return run("kubectl", *command, **more)


def sql(command: str, data: object = None) -> list[dict]:
    """Rows of one SELECT or of a command with RETURNING. Values travel apart from the command."""
    place = ["-n", "postgres", "deployment/postgres", "--"]
    psql = ["psql", "-U", "postgres", "-d", "llm_gateway", "-qAt", "-v", "ON_ERROR_STOP=1"]
    if ON_AWS:
        place = ["-n", "load-lab", "deployment/lab", "-c", "psql", "--"]
        psql = ["sh", "-c", 'psql "$LLM_GATEWAY_DATABASE_URL" -qAt -v ON_ERROR_STOP=1']
    text = f"SELECT set_config('lab.data', $lab${json.dumps(data)}$lab$, false) \\g /dev/null\n"
    wrapped = f"WITH found AS ({command}) SELECT coalesce(json_agg(found), '[]') FROM found;\n"  # noqa: S608
    out = kubectl("exec", "-i", *place, *psql, text=text + wrapped)
    return json.loads(out)


def node() -> str:
    """Where the test cluster is. On AWS the names inside the cluster are enough."""
    if ON_AWS:
        return ""
    path = "{.items[0].status.addresses[0].address}"
    return kubectl("get", "nodes", "-o", f"jsonpath={path}")


def gateway(address: str) -> str:
    return f"http://gateway.{SPACE}:8002" if ON_AWS else f"http://{address}:30002"


def provider(address: str) -> str:
    return "http://bench.load-lab:9000" if ON_AWS else f"http://{address}:30009"


@dataclass
class Who:
    workspace: str
    cap: int
    gateway_key: str
    provider_keys: dict[str, str]  # provider: the pretend key


def install_provider() -> None:
    program = (HERE / "provider.py").read_text()
    made = kubectl(
        "create", "configmap", "bench", "-n", "pretend", f"--from-literal=provider.py={program}",
        "--dry-run=client", "-o", "json",
    )  # fmt: skip
    kubectl("apply", "-f", "-", text=made)
    kubectl("apply", "-f", str(HERE / "provider.yaml"))
    kubectl("rollout", "status", "deployment/bench", "-n", "pretend", "--timeout", "2m")


def prepare() -> None:
    """Our provider and its prices, and the gateway sends its calls there."""
    if not ON_AWS:  # there, load.sh did it
        install_provider()
    prices = [{"provider": p, "model": m} for p in PROVIDERS for m in MODELS]
    add = """
        INSERT INTO prices (provider, model, starts_on, above_tokens, source,
            input_nanos_per_million, output_nanos_per_million)
        SELECT provider, model, '2026-01-01', 0, 'test', %d, %d
        FROM json_to_recordset(current_setting('lab.data')::json) AS x(provider text, model text)
        ON CONFLICT DO NOTHING RETURNING model
    """
    sql(add % (INPUT_NANOS * 10**6, OUTPUT_NANOS * 10**6), prices)


ADD_SPACES = """
INSERT INTO workspaces (id) SELECT space
FROM json_to_recordset(current_setting('lab.data')::json) AS x(space uuid) RETURNING 1
"""
ADD_APPS = """
INSERT INTO gateway_keys (workspace_id, name, key_hash) SELECT space, 'test', decode(hash, 'hex')
FROM json_to_recordset(current_setting('lab.data')::json) AS x(space uuid, hash text) RETURNING 1
"""
ADD_KEYS = """
INSERT INTO provider_keys (workspace_id, provider, encrypted_key)
SELECT space, provider, decode(sealed, 'hex')
FROM json_to_recordset(current_setting('lab.data')::json)
    AS x(space uuid, provider text, sealed text) RETURNING 1
"""
ADD_CAPS = """
INSERT INTO budgets (provider_key_id, workspace_id, cap_nanos) SELECT id, space, cap
FROM json_to_recordset(current_setting('lab.data')::json) AS x(space uuid, cap bigint)
JOIN provider_keys ON workspace_id = space RETURNING 1
"""
ADD_BACKUPS = """
INSERT INTO fallbacks (workspace_id, model, backup) SELECT space, model, backup
FROM json_to_recordset(current_setting('lab.data')::json)
    AS x(space uuid, model text, backup text) RETURNING 1
"""


def customers(number: int, cap: int = PLENTY, backups: dict[str, str] | None = None) -> list[Who]:
    """As the control API stores them: it has only the half of the key pair that locks."""
    path = "jsonpath={.data.LLM_GATEWAY_ENCRYPTION_KEY}"
    half = kubectl("get", "secret", "llm-gateway-control", "-n", SPACE, "-o", path)
    public = public_key_from_text(base64.b64decode(half).decode())
    made, rows = [], []
    for _ in range(number):
        space = uuid.uuid4()
        theirs = {p: f"fake-key-{p}-{secrets.token_hex(12)}" for p in PROVIDERS}
        who = Who(str(space), cap, new_gateway_key(), theirs)
        made.append(who)
        for provider, key in theirs.items():
            sealed = seal_provider_key(public, space, provider, key)
            rows.append({"space": who.workspace, "provider": provider, "sealed": sealed.hex()})
    spaces = [
        {"space": w.workspace, "cap": cap, "hash": hash_gateway_key(w.gateway_key).hex()}
        for w in made
    ]
    sql(ADD_SPACES, spaces)
    sql(ADD_APPS, spaces)
    sql(ADD_KEYS, rows)
    sql(ADD_CAPS, spaces)
    if backups:
        sql(
            ADD_BACKUPS,
            [
                {"space": w.workspace, "model": m, "backup": b}
                for w in made
                for m, b in backups.items()
            ],
        )
    return made


BOOKS = """
SELECT b.workspace_id AS space, k.provider, b.cap_nanos AS cap, b.spent_nanos AS spent,
    b.reserved_nanos AS reserved, c.*
FROM budgets b JOIN provider_keys k ON k.id = b.provider_key_id
LEFT JOIN LATERAL (
    SELECT count(*) AS calls, coalesce(sum(charged_nanos), 0)::bigint AS charged,
        count(*) FILTER (WHERE charged_nanos IS NULL) AS still_open,
        coalesce(sum(amount_nanos) FILTER (WHERE charged_nanos IS NULL), 0)::bigint AS held,
        count(*) FILTER (WHERE charged_nanos = amount_nanos AND amount_nanos > 0) AS in_full
    FROM calls WHERE calls.provider_key_id = b.provider_key_id
) c ON true
WHERE b.workspace_id IN (SELECT x::uuid FROM json_array_elements_text(
    current_setting('lab.data')::json) x)
"""


def check_cap(people: list[Who], address: str) -> dict:
    """The reason for all of this. Three sums for each key: the cap, our books, and the provider's
    own bill. It ends the whole test if one of them is wrong."""
    books = sql(BOOKS, [who.workspace for who in people])
    bills = httpx2.get(f"{provider(address)}/bills", timeout=10).json()["bills"]
    by_space = {who.workspace: who for who in people}
    total: Counter[str] = Counter()
    worst = 0.0
    wrong = []
    assert len(books) == len(people) * len(PROVIDERS)
    for row in books:
        key = by_space[row["space"]].provider_keys[row["provider"]]
        bill = bills.get(key, {"calls": 0, "nanos": 0})
        ours = row["spent"] + row["reserved"]
        if ours > row["cap"] or bill["nanos"] > row["cap"]:
            wrong.append({"why": "THE CAP WAS PASSED", "bill": bill, **row})
        if bill["nanos"] > ours:
            wrong.append({"why": "the provider billed more than we counted", "bill": bill, **row})
        if (row["spent"], row["reserved"]) != (row["charged"], row["held"]):
            wrong.append({"why": "the records and the budget differ", **row})
        worst = max(worst, bill["nanos"] / row["cap"], ours / row["cap"])
        for name in ("spent", "reserved", "calls", "still_open", "in_full"):
            total[name] += row[name]
        total["bill"] += bill["nanos"]
        total["billed_calls"] += bill["calls"]
    if wrong:
        RESULTS.mkdir(exist_ok=True)
        evidence = RESULTS / "WRONG.json"
        evidence.write_text(json.dumps(wrong, indent=1))
        raise SystemExit(f"STOP: {wrong[0]}\nAll of it is in {evidence}")
    return {"holds": True, "keys": len(books), "highest_share_of_a_cap": round(worst, 4), **total}


@dataclass
class Ended:
    """How one call ended, as its caller saw it."""

    model: str
    due: float  # seconds after the start of the test
    how: str = ""
    first_ms: float | None = None  # from when it was due
    total_ms: float | None = None
    provider_first_ms: float | None = None
    provider_total_ms: float | None = None
    pieces: int = 0
    longest_silence_s: float = 0
    by: str | None = None  # the model that answered


@dataclass
class Load:
    """Sends calls on a fixed schedule, whether or not earlier ones have ended."""

    url: str
    ended: list[Ended] = field(default_factory=list)
    one_connection_each: bool = False
    began: float = field(default_factory=time.perf_counter)
    open_now: int = 0
    most_open: int = 0

    async def __aenter__(self):
        connector = aiohttp.TCPConnector(limit=0, force_close=self.one_connection_each)
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=10)
        self.session = aiohttp.ClientSession(connector=connector, timeout=timeout)
        self.began = time.perf_counter()
        return self

    async def __aexit__(self, *_):
        await self.session.close()

    def clock(self) -> float:
        return time.perf_counter() - self.began

    async def call(
        self, key: str, model: str, stream: bool = True, at: float | None = None,
        max_tokens: int = 100, leave_after: int | None = None,
    ) -> Ended:  # fmt: skip
        due = self.clock() if at is None else at
        await asyncio.sleep(max(0, due - self.clock()))
        found = Ended(model, round(due, 3))
        body = {
            "model": model,
            "messages": [{"role": "user", "content": "word " * 200}],
            "stream": stream,
            "max_tokens": max_tokens,
        }
        self.open_now += 1
        self.most_open = max(self.most_open, self.open_now)
        try:
            headers = {"Authorization": f"Bearer {key}"}
            async with self.session.post(self.url, json=body, headers=headers) as answer:
                await self.read(answer, found, stream, leave_after)
        except (aiohttp.ClientError, TimeoutError, OSError) as problem:
            kind = type(problem).__name__
            found.how = f"broken after {'some' if found.pieces else 'no'} pieces: {kind}"
        self.open_now -= 1
        found.total_ms = round((self.clock() - due) * 1000, 2)
        self.ended.append(found)
        return found

    async def read(self, answer, found: Ended, stream: bool, leave_after: int | None) -> None:
        found.by = answer.headers.get("X-Gateway-Model")
        if answer.status != 200:
            data = await answer.json(content_type=None)
            code = (data.get("error") or {}).get("code") if isinstance(data, dict) else None
            found.how = f"refused: {answer.status} {code}"
            return
        if not stream:
            data = await answer.json()
            found.first_ms = round((self.clock() - found.due) * 1000, 2)
            found.provider_first_ms = found.provider_total_ms = data["provider_ms"]
            found.how = "answered"
            return
        last, error, done = self.clock(), False, False
        async for line in answer.content:
            if line == b"\n":
                continue
            now = self.clock()
            found.longest_silence_s = round(max(found.longest_silence_s, now - last), 2)
            last = now
            if line.startswith(b"data: [DONE]"):
                done = True
            elif line.startswith(b'data: {"error"'):
                error = True
            elif b'"provider_ms":' in line:
                own = float(line.rpartition(b'"provider_ms":')[2].strip(b"} \n"))
                found.provider_total_ms = own
                found.pieces += 1
                if found.first_ms is None:
                    found.first_ms = round((now - found.due) * 1000, 2)
                    found.provider_first_ms = own
                if leave_after and found.pieces >= leave_after:
                    found.how = "the caller left"
                    return
        if done and error:
            found.how = "WRONG: an error and [DONE]"
        else:
            found.how = "answered" if done else "error event" if error else "no end"


def percentiles(values: list[float]) -> dict:
    if not values:
        return {"calls": 0}
    ordered = sorted(values)
    pick = {p: ordered[min(len(ordered) - 1, int(len(ordered) * p / 100))] for p in (50, 95, 99)}
    return {"calls": len(ordered)} | {f"p{p}": round(v, 2) for p, v in pick.items()} | {
        "most": round(ordered[-1], 2)
    }  # fmt: skip


def outcomes(ended: list[Ended]) -> dict[str, int]:
    return dict(Counter(f"{e.model}: {e.how}" for e in ended).most_common())


def own_time(ended: list[Ended], what: str = "first") -> list[float]:
    """Milliseconds that the caller waited and the provider did not need, for answered calls."""
    return [
        getattr(e, f"{what}_ms") - getattr(e, f"provider_{what}_ms")
        for e in ended
        if e.how == "answered" and getattr(e, f"provider_{what}_ms") is not None
    ]


PARTS = {
    "gateway": "gateway:app",
    "provider": "provider:app",
    "database": "postgres:",
    "load maker": "experiments.cluster.",
    "monitoring": ("prometheus", "grafana", "jaeger"),
    "kubernetes": (
        "kube",
        "etcd",
        "containerd",
        "kyverno",
        "rollouts",
        "coredns",
        "metrics-server",
    ),
}


CLOCK = """
print(open('/sys/fs/cgroup/memory.current').read(), open('/sys/fs/cgroup/cpu.stat').read())
"""


def copies_use() -> tuple[list[int], float]:
    """MiB that each copy of the gateway uses now, and seconds of processor time of all so far."""
    memory, seconds = [], 0.0
    for name in [p["name"] for p in pods() if not p["stopping"]]:
        words = kubectl(
            "exec", "-n", SPACE, name, "--", "/usr/local/bin/python3.13", "-c", CLOCK
        ).split()
        memory.append(int(words[0]) // 2**20)
        seconds += int(words[words.index("usage_usec") + 1]) / 1e6
    return memory, seconds


def processor() -> dict[str, float]:
    """Seconds of processor time that each part has used so far. Kind runs on this machine, so all
    of them are ordinary programs in /proc. On AWS "whole machine" is the one of the load maker,
    and the numbers of the database are in Amazon's own pages."""
    if ON_AWS:
        return {"gateway": copies_use()[1], "whole machine": this_machine()}
    used: dict[str, float] = dict.fromkeys(PARTS, 0.0)
    for folder in Path("/proc").iterdir():
        if not folder.name.isdigit():
            continue
        with contextlib.suppress(OSError, IndexError):
            line = (folder / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            for part, signs in PARTS.items():
                if any(s in line for s in ([signs] if isinstance(signs, str) else signs)):
                    times = (folder / "stat").read_text().rpartition(")")[2].split()
                    used[part] += (int(times[11]) + int(times[12])) / os.sysconf("SC_CLK_TCK")
                    break
    used["whole machine"] = this_machine()
    return used


def this_machine() -> float:
    whole = [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
    return (sum(whole[:8]) - whole[3] - whole[4]) / os.sysconf("SC_CLK_TCK")


@contextlib.contextmanager
def measured_processor(into: dict):
    """How many of the 4 processors each part was using, on average."""
    before, began = processor(), time.perf_counter()
    yield
    after, took = processor(), time.perf_counter() - began
    into["processors_used"] = {
        # A program that ended meanwhile takes its time with it, so never below zero.
        name: round(max(0.0, after[name] - before[name]) / took, 2)
        for name in after
    }


MACHINE = (
    "AWS Frankfurt: provider and load maker on one c7i.xlarge, gateway on three t3.large, database "
    "db.t4g.small with a standby. Without CloudFront and load balancer"
    if ON_AWS
    else "Xeon 8488C, 4 processors (2 cores), 15.3 GiB; cluster, database, provider and load maker "
    "all on this one machine"
)


def save(name: str, found: dict, timings: list[Ended] | None = None) -> None:
    about = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "commit": run("git", "rev-parse", "--short", "HEAD").strip(),
        "machine": MACHINE,
    }
    if timings is not None:
        names = list(Ended.__dataclass_fields__)
        found["each_call"] = {"columns": names, "rows": [list(asdict(e).values()) for e in timings]}
    RESULTS.mkdir(exist_ok=True)
    with (RESULTS / f"{name}.jsonl").open("a") as file:
        file.write(json.dumps(about | found, separators=(",", ":")) + "\n")


def show(title: str, found: dict) -> None:
    print(
        f"{title}: "
        + json.dumps({k: v for k, v in found.items() if k not in ("each_call", "own_first_ms")})
    )


def rollout(path: str) -> str:
    return kubectl("get", "rollout", "gateway", "-n", SPACE, "-o", f"jsonpath={{{path}}}")


def pods() -> list[dict]:
    found = json.loads(kubectl(
        "get", "pods", "-n", SPACE, "-o", "json",
        "-l", "app.kubernetes.io/component=gateway",
    ))  # fmt: skip
    return [
        {
            "name": p["metadata"]["name"],
            "node": p["spec"].get("nodeName"),
            "stopping": "deletionTimestamp" in p["metadata"],
            "ready": any(
                c["type"] == "Ready" and c["status"] == "True"
                for c in p["status"].get("conditions", [])
            ),
        }
        for p in found["items"]
    ]


def configure(least: int, most: int) -> None:
    """Brings all copies to these settings at once, without the steps of an update."""
    run(
        "helm", "upgrade", "llm-gateway", "deploy/chart", "-n", "llm-gateway", "--reuse-values",
        "--set-string", "gateway.env.PRETEND_PROVIDER=http://bench.pretend:9000",
        "--set", f"gateway.copies={least},gateway.mostCopies={most}",
    )  # fmt: skip
    while rollout(".status.observedGeneration") != rollout(".metadata.generation"):
        time.sleep(0.5)
    if rollout(".status.phase") != "Healthy":
        at_once = '{"status":{"promoteFull":true}}'
        kubectl(
            "patch", "rollout", "gateway", "-n", "llm-gateway", "--subresource", "status",
            "--type", "merge", "-p", at_once,
        )  # fmt: skip
    for _ in range(240):
        ready = sum(p["ready"] and not p["stopping"] for p in pods())
        if rollout(".status.phase") == "Healthy" and least <= ready <= most:
            print(f"{ready} copies")
            return
        time.sleep(1)
    raise TimeoutError("the copies never became ready")


if __name__ == "__main__":
    prepare()
    configure(int(sys.argv[1]), int(sys.argv[2]))
