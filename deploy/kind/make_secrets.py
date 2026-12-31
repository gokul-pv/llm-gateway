"""Prints new, random secrets for a test cluster, for "kubectl create -f -". They are made here and
stay in the cluster: nothing is written to a file, and no program gets one as an argument.
"""

import json
import secrets

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from backend.shared.keys import private_key_text, public_key_text
from backend.tests.pretend_github import CLIENT_ID, SECRET

owner, programs = secrets.token_hex(16), secrets.token_hex(16)
server = "postgres.postgres:5432/llm_gateway"
theirs = f"postgresql://llm_gateway_app:{programs}@{server}"
pair = X25519PrivateKey.generate()

WANTED = {
    ("postgres", "postgres"): {"POSTGRES_PASSWORD": owner, "POSTGRES_DB": "llm_gateway"},
    ("llm-gateway", "llm-gateway-owner"): {
        "LLM_GATEWAY_DATABASE_URL": f"postgresql://postgres:{owner}@{server}",
        "LLM_GATEWAY_APP_DATABASE_URL": theirs,
    },
    ("llm-gateway", "llm-gateway-control"): {
        "LLM_GATEWAY_DATABASE_URL": theirs,
        "LLM_GATEWAY_ENCRYPTION_KEY": public_key_text(pair.public_key()),
        "LLM_GATEWAY_GITHUB_CLIENT_ID": CLIENT_ID,
        "LLM_GATEWAY_GITHUB_CLIENT_SECRET": SECRET,
    },
    ("llm-gateway", "llm-gateway-gateway"): {
        "LLM_GATEWAY_DATABASE_URL": theirs,
        "LLM_GATEWAY_DECRYPTION_KEY": private_key_text(pair),
    },
}

items = [
    {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"namespace": space, "name": name},
        "stringData": values,
    }
    for (space, name), values in WANTED.items()
]
print(json.dumps({"apiVersion": "v1", "kind": "List", "items": items}))
