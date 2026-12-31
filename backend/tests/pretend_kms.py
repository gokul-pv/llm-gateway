"""A pretend KMS, and the agent that gives a pod its identity on AWS.

It "locks" by remembering: each locked text belongs to one key, one context and one opened text.
The real KMS was never asked in a test.
"""

import base64
import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "arn:aws:kms:eu-central-1:123456789012:key/11111111-2222-3333-4444-555555555555"
CONTEXT = {"purpose": "llm-gateway-decryption-key"}
LOCKED = base64.b64encode(b"locked " * 20).decode()
IDENTITY = {
    "AccessKeyId": "fake-id",
    "SecretAccessKey": "planted-identity-secret",
    "Token": "planted-identity-token",
    "Expiration": "2099-01-01T00:00:00Z",
}


class PretendKms:
    def __init__(self, opened: bytes) -> None:
        self.opened, self.context, self.key = opened, CONTEXT, KEY
        self.silent_seconds = 0.0
        self.identity: dict[str, str] | None = IDENTITY
        self.asked: list[dict] = []
        self.address = ""

    def answer(self, asked: dict) -> tuple[int, dict]:
        time.sleep(self.silent_seconds)
        if asked["KeyId"] != self.key:
            # The real one names the caller and the key too. The secret is planted by us.
            return 400, {"__type": "AccessDeniedException", "message": "planted-identity-secret"}
        if asked["CiphertextBlob"] != LOCKED or asked.get("EncryptionContext") != self.context:
            return 400, {"__type": "InvalidCiphertextException", "message": ""}
        return 200, {"KeyId": self.key, "Plaintext": base64.b64encode(self.opened).decode()}


@contextmanager
def running_kms(opened: bytes) -> Iterator[PretendKms]:
    kms = PretendKms(opened)

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/x-amz-json-1.1")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # the agent
            self.reply(200, kms.identity) if kms.identity else self.reply(403, {})

        def do_POST(self) -> None:
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            kms.asked.append(asked)
            self.reply(*kms.answer(asked))

        def log_message(self, *_: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    kms.address = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield kms
    finally:
        server.shutdown()
        server.server_close()
