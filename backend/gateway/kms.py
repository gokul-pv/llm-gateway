"""The key that opens provider keys, from a setting or locked by AWS KMS.

On AWS the setting holds only a locked copy. KMS, Amazon's key service, opens it once at the start,
and only for this program. It then stays in memory. See decision 26, in docs/decisions.
"""

import base64

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from backend.shared.keys import private_key_from_text
from backend.shared.settings import GatewaySettings

ADDRESS: str | None = None  # AWS's own. Only a test changes it
# Part of the lock, but no secret: KMS opens it only for somebody who names the same. Also in
# deploy/terraform/gateway.tf and deploy/aws/send-secrets.sh.
CONTEXT = {"purpose": "llm-gateway-decryption-key"}


def decryption_key(settings: GatewaySettings) -> X25519PrivateKey:
    if settings.decryption_key:
        return private_key_from_text(settings.decryption_key.get_secret_value())
    assert settings.locked_decryption_key and settings.kms_key  # noqa: S101 - settings.py checked
    opened = _open(settings.locked_decryption_key, settings.kms_key)
    try:
        return private_key_from_text(opened.decode())
    except ValueError:
        # "from None" here and below: the first error could show a part of the key.
        raise RuntimeError(
            "KMS opened the setting, but there was no decryption key in it"
        ) from None


def _open(locked: str, key: str) -> bytes:
    # Imported only here: a laptop does not need it.
    import botocore.session
    from botocore.config import Config
    from botocore.credentials import ContainerProvider, CredentialResolver
    from botocore.exceptions import BotoCoreError, ClientError

    session = botocore.session.Session()
    # Only the short-lived identity that the cluster gives to this pod, never a stored password.
    session.register_component("credential_provider", CredentialResolver([ContainerProvider()]))
    config = Config(
        connect_timeout=3,
        read_timeout=5,
        retries={"total_max_attempts": 2, "mode": "standard"},
        ignore_configured_endpoint_urls=True,
    )
    region = key.split(":")[3]
    try:
        kms = session.create_client("kms", region, endpoint_url=ADDRESS, config=config)
        answer = kms.decrypt(
            CiphertextBlob=base64.b64decode(locked), KeyId=key, EncryptionContext=CONTEXT
        )
    except ClientError as problem:
        reason = problem.response.get("Error", {}).get("Code") or "no reason"
        raise RuntimeError(f"KMS did not open the decryption key: {reason}") from None
    except (BotoCoreError, ValueError, OSError) as problem:
        raise RuntimeError(f"KMS did not answer: {type(problem).__name__}") from None
    return answer["Plaintext"]
