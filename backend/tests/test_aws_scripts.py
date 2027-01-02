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

type Answers = list[tuple[str, int, str]]


class Computer:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        for name in ("aws", "kubectl", "terraform", "sleep"):
            program = folder / name
            source = (ROOT / "backend/tests/pretend_program.py").read_text()
            program.write_text(f"#!{sys.executable}\n{source}")
            program.chmod(program.stat().st_mode | stat.S_IXUSR)

    def run(self, script: str, answers: Answers, typed: str = "") -> subprocess.CompletedProcess:
        (self.folder / "answers.json").write_text(json.dumps(answers))
        (self.folder / "calls.jsonl").write_text("")
        env = {"PATH": f"{self.folder}:{os.environ['PATH']}", "HOME": str(self.folder)}
        command = ["bash", str(SCRIPTS / script)]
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


# --- versions


def test_the_tools_are_the_ones_of_the_development_server():
    ours, theirs = (SCRIPTS / "tools.sh").read_text(), (ROOT / "deploy/tools.sh").read_text()
    versions = re.findall(r"\b[A-Z]+=[0-9.]+", ours)
    checksums = re.findall(r"\b[0-9a-f]{64}\b", ours)
    assert (len(versions), len(checksums)) == (3, 3)
    assert all(each in theirs for each in versions + checksums)
