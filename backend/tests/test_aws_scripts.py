"""The scripts in deploy/aws/, with pretend programs instead of aws, kubectl and terraform.

They show what the scripts send and hide. They cannot show that AWS accepts it.
"""

import base64
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from backend.shared.keys import private_key_from_text, public_key_from_text
from backend.shared.settings import ControlSettings, GatewaySettings, Settings, load_settings
from experiments.common.processes import ROOT

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("jq"), reason="the scripts are for CloudShell"
)
SCRIPTS = ROOT / "deploy/aws"
ACCOUNT = "123456789012"
KEY = f"arn:aws:kms:eu-central-1:{ACCOUNT}:key/11111111-2222-3333-4444-555555555555"
LOCKED = base64.b64encode(b"locked " * 20).decode()
MASTER = json.dumps({"username": "llm_gateway_owner", "password": "planted/master?:#%"})

type Answers = list[tuple[str, int, str | list[str]]]


class Computer:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        for name in ("aws", "kubectl", "terraform", "helm", "sleep"):
            program = folder / name
            source = (ROOT / "backend/tests/pretend_program.py").read_text()
            program.write_text(f"#!{sys.executable}\n{source}")
            program.chmod(program.stat().st_mode | stat.S_IXUSR)

    def run(
        self, script: str, answers: Answers, typed: str = "", args: tuple[str, ...] = ()
    ) -> subprocess.CompletedProcess:
        (self.folder / "answers.json").write_text(json.dumps(answers))
        (self.folder / "calls.jsonl").write_text("")
        env = {"PATH": f"{self.folder}:{os.environ['PATH']}", "HOME": str(self.folder)}
        command = ["bash", str(SCRIPTS / script), *args]
        return subprocess.run(command, env=env, input=typed, capture_output=True, text=True)  # noqa: S603

    def calls(self, start: str = "") -> list[dict]:
        lines = (self.folder / "calls.jsonl").read_text().splitlines()
        return [call for call in map(json.loads, lines) if call["call"].startswith(start)]


@pytest.fixture
def computer(tmp_path) -> Computer:
    return Computer(tmp_path)


# --- send-secrets.sh

TYPED = "fake-client-id\nplanted-github-secret\n"
CLUSTER: Answers = [
    ("sts get-caller-identity", 0, f"arn:aws:sts::{ACCOUNT}:assumed-role/Admin/ann"),
    ("iam get-role", 0, f"arn:aws:iam::{ACCOUNT}:role/a/path/Admin"),
    ("describe-access-entry", 1, ""),
    ("kms describe-key", 0, KEY),
    ("kms encrypt", 0, LOCKED),
    ("rds describe-db-instances", 0, "db.example.com\tarn:aws:secretsmanager:x"),
    ("get-secret-value", 0, MASTER),
]
NEW = CLUSTER + [("get secret llm-gateway-gateway", 0, "")]
AGAIN = CLUSTER + [("get secret llm-gateway-gateway", 0, "secret/llm-gateway-gateway")]


def sent(computer: Computer) -> dict[str, dict[str, str]]:
    bodies = [json.loads(call["input"]) for call in computer.calls("kubectl apply")]
    return {body["metadata"]["name"]: body["stringData"] for body in bodies}


def test_the_secrets_fit_the_programs(computer):
    done = computer.run("send-secrets.sh", NEW, TYPED)
    assert done.returncode == 0, done.stderr
    secrets = sent(computer)

    owner = secrets["llm-gateway-owner"]
    app_address = owner.pop("LLM_GATEWAY_APP_DATABASE_URL")
    address = load_settings(owner, Settings).database_url.get_secret_value()
    assert address == (
        "postgresql://llm_gateway_owner:planted%2Fmaster%3F%3A%23%25@db.example.com:5432/llm_gateway"
        "?sslmode=require"
    )
    assert re.search(r"//llm_gateway_app:[0-9a-f]{64}@db\.example\.com:5432/", app_address)

    addresses = {"PUBLIC_URL": "https://a.example.com", "GATEWAY_URL": "https://b.example.com"}
    from_chart = {f"LLM_GATEWAY_{name}": value for name, value in addresses.items()}
    control = load_settings(secrets["llm-gateway-control"] | from_chart, ControlSettings)
    gateway = load_settings(secrets["llm-gateway-gateway"], GatewaySettings)
    assert control.database_url.get_secret_value() == app_address
    assert gateway.database_url.get_secret_value() == app_address
    assert control.github_client_secret.get_secret_value() == "planted-github-secret"
    assert (gateway.kms_key, gateway.locked_decryption_key) == (KEY, LOCKED)

    (encrypt,) = computer.calls("aws kms encrypt")
    assert "--encryption-context purpose=llm-gateway-decryption-key" in encrypt["call"]
    private = private_key_from_text(encrypt["input"])
    assert private.public_key() == public_key_from_text(control.encryption_key)


def test_no_secret_is_shown_or_in_an_argument(computer):
    done = computer.run("send-secrets.sh", NEW, TYPED)
    (encrypt,) = computer.calls("aws kms encrypt")
    app = sent(computer)["llm-gateway-owner"]["LLM_GATEWAY_APP_DATABASE_URL"]
    password = app.split(":")[2].split("@")[0]
    seen = done.stdout + done.stderr + "".join(call["call"] for call in computer.calls())
    for secret in ("planted", encrypt["input"], password):
        assert secret not in seen
    # Only the locked half goes to the cluster.
    assert not any(encrypt["input"] in call["input"] for call in computer.calls("kubectl"))


def test_a_second_run_keeps_the_key_pair(computer):
    done = computer.run("send-secrets.sh", AGAIN, TYPED)
    assert done.returncode == 0, done.stderr
    assert not sent(computer) and not computer.calls("aws kms")
    (patch,) = computer.calls("kubectl patch secret llm-gateway-control")
    assert json.loads(patch["input"])["stringData"] == {
        "LLM_GATEWAY_GITHUB_CLIENT_ID": "fake-client-id",
        "LLM_GATEWAY_GITHUB_CLIENT_SECRET": "planted-github-secret",
    }


@pytest.mark.parametrize(
    "broken",
    ["kms describe-key", "kms encrypt", "rds describe-db-instances", "get-secret-value"],
)
def test_nothing_is_sent_when_a_step_fails(computer, broken):
    done = computer.run("send-secrets.sh", [(broken, 1, ""), *NEW], TYPED)
    assert done.returncode != 0
    assert not sent(computer)


def test_the_role_and_not_the_visit_gets_into_the_cluster(computer):
    computer.run("send-secrets.sh", NEW, TYPED)
    (entry,) = computer.calls("aws eks create-access-entry")
    assert f"arn:aws:iam::{ACCOUNT}:role/a/path/Admin" in entry["call"]


# --- bootstrap.sh

FRESH: Answers = [
    ("sts get-caller-identity", 0, ACCOUNT),
    ("head-bucket|get-open-id|get-policy|get-role|delete-budget", 255, ""),
]
BEFORE: Answers = [("sts get-caller-identity", 0, ACCOUNT)]


def document(call: str, option: str) -> dict:
    return json.JSONDecoder().raw_decode(call.split(f"{option} ", 1)[1])[0]


@pytest.mark.parametrize(
    ("answers", "command"),
    [(FRESH, "aws iam create-role"), (BEFORE, "aws iam update-assume-role-policy")],
)
def test_only_this_repository_and_environment_can_take_the_role(computer, answers, command):
    done = computer.run("bootstrap.sh", answers, "ann@example.com\n")
    assert done.returncode == 0, done.stderr
    (role,) = computer.calls(command)
    option = "--assume-role-policy-document" if answers is FRESH else "--policy-document"
    (rule,) = document(role["call"], option)["Statement"]
    github = "token.actions.githubusercontent.com"
    assert rule["Condition"] == {
        "StringEquals": {
            f"{github}:aud": "sts.amazonaws.com",
            f"{github}:sub": "repo:gokul-pv@25975535/llm-gateway@1515096805:environment:aws",
            f"{github}:ref": "refs/heads/main",
        }
    }


def test_the_deploy_role_cannot_make_itself_stronger(computer):
    computer.run("bootstrap.sh", FRESH, "ann@example.com\n")
    (rights,) = computer.calls("aws iam put-role-policy")
    rules = document(rights["call"], "--policy-document")["Statement"]
    limited = "arn:aws:iam::123456789012:policy/github-llm-gateway-boundary"
    for rule in rules:
        changes = [each for each in rule["Action"] if re.search(r"iam:(Create|Put|Attach)", each)]
        if changes and changes != ["iam:CreateServiceLinkedRole"]:
            assert rule["Condition"]["StringEquals"] == {"iam:PermissionsBoundary": limited}
        if any("iam:" in each for each in rule["Action"]) or rule["Action"] == "iam:PassRole":
            assert rule["Resource"].startswith("arn:aws:iam::123456789012:role/")
        assert not {"*", "iam:*", "kms:*", "secretsmanager:*"} & set(rule["Action"])
        assert "secretsmanager:GetSecretValue" not in rule["Action"]
    (made,) = computer.calls("aws iam create-policy")
    assert "iam:" not in str(document(made["call"], "--policy-document"))
    (budget,) = computer.calls("aws budgets create-budget")
    notices = budget["call"].split("--notifications-with-subscribers ")[1]
    assert [each["Notification"]["Threshold"] for each in json.loads(notices)] == [50, 100, 100]


def test_a_second_bootstrap_makes_nothing_twice(computer):
    done = computer.run("bootstrap.sh", BEFORE, "ann@example.com\n")
    assert done.returncode == 0, done.stderr
    made = [call["call"] for call in computer.calls("aws") if re.search(r" create-", call["call"])]
    assert len(made) == 1 and "create-budget" in made[0]


def test_the_alarm_needs_an_email_address(computer):
    assert computer.run("bootstrap.sh", FRESH, 'x"@example.com\n').returncode == 1
    assert not computer.calls("aws budgets")


# --- remove.sh

ARN = f"arn:aws:%s:eu-central-1:{ACCOUNT}:%s"


def resources(*found: str) -> tuple[str, int, str]:
    return ("get-resources --region eu-central-1", 0, "\n".join(found))


def test_removal_succeeds_only_when_nothing_is_left(computer):
    assert computer.run("remove.sh", []).returncode == 0

    database = ARN % ("rds", "db:llm-gateway")
    done = computer.run("remove.sh", [resources(database)])
    assert (done.returncode, database in done.stderr) == (1, True)


@pytest.mark.parametrize(
    ("arn", "state", "code"),
    [
        (ARN % ("kms", "key/1"), "PendingDeletion", 0),
        (ARN % ("kms", "key/1"), "Enabled", 1),
        (ARN % ("ec2", "instance/i-1"), "terminated", 0),
        (ARN % ("ec2", "instance/i-1"), "", 0),
        (ARN % ("ec2", "instance/i-1"), "running", 1),
    ],
)
def test_what_is_already_ending_is_no_leftover(computer, arn, state, code):
    answers: Answers = [resources(arn), ("describe-key|describe-instances", 0, state)]
    assert computer.run("remove.sh", answers).returncode == code


@pytest.mark.parametrize("silent", ["get-resources", "describe-instances"])
def test_a_failed_question_does_not_count_as_nothing_left(computer, silent):
    machine = resources(ARN % ("ec2", "instance/i-1"))
    assert computer.run("remove.sh", [(silent, 255, ""), machine]).returncode != 0


def test_a_blocked_removal_is_tidied_and_tried_once_more(computer):
    answers: Answers = [
        ("terraform output", 0, "vpc-1"),
        ("terraform destroy", 1, ""),
        ("describe-security-groups", 0, "sg-1"),
        ("describe-network-interfaces", 0, "eni-1"),
    ]
    assert computer.run("remove.sh", answers).returncode != 0
    assert len(computer.calls("terraform destroy")) == 2
    assert computer.calls("aws ec2 delete-security-group --group-id sg-1")
    assert computer.calls("aws ec2 delete-network-interface --network-interface-id eni-1")


COPY = "db-instance-id,Values=llm-gateway-restored"


def test_what_terraform_does_not_know_goes_first(computer):
    answers: Answers = [
        ("starts_with", 0, "llm-gateway-restored"),
        ("list-nodegroups", 0, "llm-gateway-load"),
        # AWS refuses the first try, because it still makes the copy.
        (COPY, 0, ["creating", "available", "deleting"]),
        ("delete-db-instance", 255, ""),
    ]
    assert computer.run("remove.sh", answers).returncode == 0
    order = [call["call"] for call in computer.calls()]
    removed = [next(i for i, c in enumerate(order) if each in c) for each in (
        "delete-nodegroup --cluster-name llm-gateway --nodegroup-name llm-gateway-load",
        "delete-db-instance --db-instance-identifier llm-gateway-restored --skip-final-snapshot",
        "wait nodegroup-deleted",
        "wait db-instance-deleted",
        "terraform destroy",
    )]  # fmt: skip
    assert removed == sorted(removed)
    assert len(computer.calls("aws rds delete-db-instance")) == 2


def test_terraform_still_removes_its_part_when_the_rest_stays(computer):
    computer.run("remove.sh", [("starts_with", 255, "")])
    assert computer.calls("terraform destroy")


# --- restore.sh


def books(now: int, calls: int = 3, nanos: int = 5_000, wrong: int = 0) -> str:
    one = {
        "tables": {"calls": [calls, f"fingerprint of {nanos}"]},
        "settled_calls": calls,
        "charged_nanos": str(nanos),
        "spent_nanos": str(nanos),
        "wrong_budgets": wrong,
    }
    return json.dumps({"now": now, "books": {"llm_gateway": one}})


NOW = 1_800_000_000
RESTORE: Answers = [
    (COPY, 0, ["", "creating", "available", "available", "deleting", ""]),
    ("LatestRestorableTime", 0, ["None", "2027-01-15T07:59:00+00:00", "2027-01-15T08:05:00+00:00"]),
    ("VpcSecurityGroups", 0, "sg-1"),
    ("PubliclyAccessible", 0, "copy.example.com\tFalse"),
    ("get deployment control", 0, "ghcr.io/x/llm-gateway:1@sha256:0"),
    ("get pod", 0, "Succeeded"),
    ("logs books-1", 0, books(NOW)),
    ("logs books-2", 0, books(NOW + 10)),
    ("logs books-3", 0, books(NOW + 2000)),
    ("logs books-4", 0, books(NOW + 2010, calls=4)),
]
DELETE = "aws rds delete-db-instance --db-instance-identifier llm-gateway-restored"


def test_a_restored_copy_is_private_compared_and_removed(computer):
    done = computer.run("restore.sh", RESTORE)
    assert done.returncode == 0, done.stderr
    (order,) = computer.calls("aws rds restore-db-instance-to-point-in-time")
    for part in (
        "--source-db-instance-identifier llm-gateway ",
        "--target-db-instance-identifier llm-gateway-restored ",
        "--restore-time 2027-01-15T08:00:05Z ",  # between the two looks
        "--db-subnet-group-name llm-gateway ",
        "--vpc-security-group-ids sg-1 ",
        "--no-publicly-accessible ",
        "--tags Key=Project,Value=llm-gateway ",
    ):
        assert part in order["call"]
    assert len(computer.calls("aws rds describe-db-instances --db-instance-identifier llm-gateway "
                              "--output text --query DBInstances[0].Latest")) == 3  # fmt: skip
    pods = [
        json.loads(call["input"]) for call in computer.calls("kubectl --namespace llm-gateway a")
    ]
    assert [pod["spec"]["containers"][0]["command"][-1] for pod in pods] == [
        "", "", "copy.example.com", "",
    ]  # fmt: skip
    assert len(computer.calls(DELETE)) == 1
    assert "The copy holds every row" in done.stdout and "The copy is gone." in done.stdout
    assert "only in the real database: 1\n" in done.stdout


@pytest.mark.parametrize(
    ("broken", "says"),
    [
        (("restore-db-instance-to-point-in-time", 255, ""), ""),
        (("PubliclyAccessible", 0, "copy.example.com\tTrue"), "public address"),
        (("PubliclyAccessible", 255, ""), "public address"),
        (("get pod books-3", 0, "Failed"), "could not be read"),
        (("logs books-3", 0, books(NOW, nanos=5_001)), "NOT THE SAME"),
        (("logs books-3", 255, ""), ""),
    ],
)
def test_the_copy_goes_away_also_when_a_step_fails(computer, broken, says):
    done = computer.run("restore.sh", [broken, *RESTORE])
    assert done.returncode != 0
    assert says in done.stderr
    assert "holds every row" not in done.stdout
    assert computer.calls(DELETE) and "The copy is gone." in done.stdout


def test_the_removal_waits_until_aws_allows_it(computer):
    answers: Answers = [
        # The connection breaks, but AWS has the order and makes the copy. It refuses to delete it.
        ("restore-db-instance-to-point-in-time", 255, ""),
        (COPY, 0, ["", "creating", "creating", "available", "deleting", ""]),
        ("delete-db-instance", 255, ""),
    ]
    done = computer.run("restore.sh", [*answers, *RESTORE])
    assert done.returncode != 0
    assert len(computer.calls(DELETE)) == 3 and "The copy is gone." in done.stdout


def test_a_copy_that_stays_is_said_loudly(computer):
    stays: Answers = [(COPY, 0, ["", "available"]), ("delete-db-instance", 255, "")]
    done = computer.run("restore.sh", [*stays, *RESTORE])
    assert done.returncode == 1
    assert "STILL THERE AND COSTS MONEY" in done.stderr
    assert "delete-db-instance --db-instance-identifier llm-gateway-restored" in done.stderr


def test_a_forgotten_copy_goes_first(computer):
    again: Answers = [(COPY, 0, ["available", "available", "", "creating", "available", "x", ""])]
    done = computer.run("restore.sh", [*again, *RESTORE])
    assert done.returncode == 0, done.stderr
    calls = [call["call"] for call in computer.calls("aws rds")]
    first = next(i for i, call in enumerate(calls) if call.startswith(DELETE))
    assert first < next(i for i, call in enumerate(calls) if "restore-db-instance" in call)


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        (("logs books-2", 0, books(NOW + 10, calls=4)), "Somebody is using the server"),
        (("logs books-.", 0, books(NOW, calls=0)), "no call in the records"),
        (("LatestRestorableTime", 0, "None"), "cannot restore that moment"),
    ],
)
def test_nothing_is_restored_without_something_to_prove(computer, answer, says):
    done = computer.run("restore.sh", [answer, *RESTORE])
    assert (done.returncode, says in done.stderr) == (1, True)
    assert not computer.calls("aws rds restore") and not computer.calls(DELETE)


# --- experiments/cluster/aws/load.sh

LOAD = str(ROOT / "experiments/cluster/aws/load.sh")
OWNER = "postgresql://llm_gateway_owner:planted%2Fmaster@db.example.com:5432/llm_gateway?sslmode=require"
MAIN_GROUP = {
    "clusterName": "llm-gateway",
    "nodeRole": "arn:role",
    "subnets": ["subnet-1", "subnet-2"],
    "launchTemplate": {"id": "lt-1", "version": "3", "name": "llm-gateway-nodes"},
}
UP: Answers = [
    ("describe-nodegroup .*llm-gateway-load", 254, ""),
    ("describe-nodegroup", 0, json.dumps({"nodegroup": MAIN_GROUP})),
    ("get secret llm-gateway-gateway", 0, ""),
    (
        "get secret llm-gateway-owner",
        0,
        json.dumps(
            {"data": {"LLM_GATEWAY_DATABASE_URL": base64.b64encode(OWNER.encode()).decode()}}
        ),
    ),
    ("helm get values", 0, json.dumps({"image": {"tag": "1"}, "databaseEgress": [], "x": 1})),
]


def load_secrets(computer: Computer) -> dict[str, dict[str, str]]:
    bodies = [
        json.loads(call["input"])
        for call in computer.calls("kubectl apply --server-side --namespace load-test")
    ]
    return {body["metadata"]["name"]: body["stringData"] for body in bodies}


def test_the_load_test_gets_nothing_of_the_product(computer):
    done = computer.run(LOAD, UP, args=("up",))
    assert done.returncode == 0, done.stderr
    secrets = load_secrets(computer)
    (made,) = computer.calls("kubectl --namespace llm-gateway exec")
    administrator, password = made["input"].split()
    assert administrator == OWNER
    place = "@db.example.com:5432/load_test?sslmode=require"
    owner = secrets["llm-gateway-owner"]["LLM_GATEWAY_DATABASE_URL"]
    assert owner == f"postgresql://load_test_owner:{password}{place}"
    # The administrator's password goes into that one program and nowhere else.
    inputs = [call["input"] for call in computer.calls() if "planted" in call["input"]]
    assert inputs == [made["input"]]
    gateway = load_settings(secrets["llm-gateway-gateway"], GatewaySettings)
    address = gateway.database_url.get_secret_value()
    assert re.fullmatch(
        r"postgresql://load_test_app:[0-9a-f]{64}@db\.example\.com:5432/load_test\?sslmode=require",
        address,
    )
    assert gateway.decryption_key and not gateway.kms_key
    public = public_key_from_text(secrets["llm-gateway-control"]["LLM_GATEWAY_ENCRYPTION_KEY"])
    private = secrets["llm-gateway-gateway"]["LLM_GATEWAY_DECRYPTION_KEY"]
    assert private_key_from_text(private).public_key() == public

    seen = done.stdout + done.stderr + "".join(call["call"] for call in computer.calls())
    for secret in ("planted", password, private, address):
        assert secret not in seen
    changes = [
        c["call"] for c in computer.calls("kubectl") if re.search("apply|delete|patch", c["call"])
    ]
    assert changes and not [call for call in changes if "--namespace llm-gateway " in call]


def test_the_load_machine_is_tagged_and_closed_to_others(computer):
    computer.run(LOAD, UP, args=("up",))
    (made,) = computer.calls("aws eks create-nodegroup")
    group = json.loads(made["input"])
    assert group["nodegroupName"] == "llm-gateway-load"
    assert group["tags"] == {"Project": "llm-gateway"}
    assert group["taints"] == [{"key": "purpose", "value": "load", "effect": "NO_SCHEDULE"}]
    assert group["launchTemplate"] == {"id": "lt-1", "version": "3"}
    assert group["scalingConfig"]["maxSize"] == 1


def test_a_second_start_keeps_the_machine_and_the_keys(computer):
    again: Answers = [
        ("describe-nodegroup", 0, "{}"),
        ("get secret llm-gateway-gateway", 0, "secret/llm-gateway-gateway"),
    ]
    assert computer.run(LOAD, [*again, *UP], args=("up",)).returncode == 0
    assert not load_secrets(computer) and not computer.calls("aws eks create-nodegroup")


@pytest.mark.parametrize(
    ("says", "does"),
    [
        (
            "BREAK failover ",
            "aws rds reboot-db-instance --db-instance-identifier llm-gateway --force",
        ),
        (
            "BREAK machine node-2",
            "aws ec2 terminate-instances --instance-ids i-2 --skip-os-shutdown",
        ),
    ],
)
def test_the_owners_shell_breaks_what_the_load_maker_asks_for(computer, says, does):
    answers: Answers = [
        ("exec deployment/lab", 0, f"before\n{says}\nafter"),
        ("get node node-2", 0, "aws:///eu-central-1a/i-2"),
    ]
    what = says.split()[1]
    done = computer.run(LOAD, answers, args=("test", "failures", what))
    assert done.returncode == 0, done.stderr
    assert len(computer.calls(does)) == 1 and "after" in done.stdout


def test_a_load_machine_that_stays_is_said_loudly(computer):
    done = computer.run(LOAD, [("wait nodegroup-deleted", 255, "")], args=("down",))
    assert (done.returncode, "COSTS MONEY" in done.stderr) == (1, True)
    assert computer.calls("aws eks delete-nodegroup")


@pytest.mark.skipif(not shutil.which("helm") or not shutil.which("kubectl"), reason="needs Helm")
def test_the_pretend_provider_is_one_visible_exception(tmp_path):
    folder = ROOT / "experiments/cluster/aws"
    chart = ["helm", "template", "load-test", "deploy/chart", "--namespace", "load-test"]
    chart += ["--set", "image.tag=1", "--values", str(folder / "values.yaml")]
    made = subprocess.run(chart, cwd=ROOT, capture_output=True, text=True, check=True).stdout  # noqa: S603
    (tmp_path / "chart.yaml").write_text(made)
    shutil.copy(folder / "kustomization.yaml", tmp_path)
    build = ["kubectl", "kustomize", str(tmp_path)]
    patched = subprocess.run(build, capture_output=True, text=True, check=True).stdout  # noqa: S603
    before, after = (
        {
            (each["kind"], each["metadata"]["name"]): each
            for each in yaml.safe_load_all(text)
            if each
        }
        for text in (made, patched)
    )
    rollout = after[("Rollout", "gateway")]["spec"]["template"]["spec"]
    assert rollout.pop("volumes") == [{"name": "pretend", "configMap": {"name": "pretend-gateway"}}]
    (mount,) = rollout["containers"][0].pop("volumeMounts")
    assert mount["mountPath"] == "/app/pretend_gateway.py"
    assert after == before
    # The image still needs its signature, and everything internal stays closed.
    policy = after[("NamespacedImageValidatingPolicy", "only-our-signed-images")]["spec"]
    assert "matchConditions" not in policy and policy["validationActions"] == ["Deny"]
    assert ("NetworkPolicy", "refuse-by-default") in after


# --- versions


def test_the_tools_are_the_ones_of_the_development_server():
    ours, theirs = (SCRIPTS / "tools.sh").read_text(), (ROOT / "deploy/tools.sh").read_text()
    versions = re.findall(r"\b[A-Z]+=[0-9.]+", ours)
    checksums = re.findall(r"\b[0-9a-f]{64}\b", ours)
    assert (len(versions), len(checksums)) == (3, 3)
    assert all(each in theirs for each in versions + checksums)
