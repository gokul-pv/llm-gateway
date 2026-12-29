"""Put a customer into the database directly. Later the control API does this."""

import asyncio
import secrets
from dataclasses import dataclass
from uuid import UUID

import asyncpg
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from backend.shared.keys import hash_gateway_key, private_key_text, seal_provider_key

PRIVATE_KEY = X25519PrivateKey.generate()
PROVIDER_KEY = "sk-planted-provider-key"
# $0.15 for a million input tokens and $0.75 for a million output tokens, in nano-dollars.
INPUT_PRICE, OUTPUT_PRICE = 150_000_000, 750_000_000


@dataclass
class Customer:
    workspace: UUID
    provider_key: UUID
    gateway_key: str


async def _add(url: str, cap: int, models: tuple[str, ...], provider: str) -> Customer:
    connection = await asyncpg.connect(url)
    try:
        for model in models:
            await connection.execute(
                "INSERT INTO prices (provider, model, starts_on, above_tokens, source, "
                "input_nanos_per_million, output_nanos_per_million) "
                "VALUES ($1, $2, '2026-01-01', 0, 'test', $3, $4) ON CONFLICT DO NOTHING",
                provider,
                model,
                INPUT_PRICE,
                OUTPUT_PRICE,
            )
        workspace = await connection.fetchval("INSERT INTO workspaces DEFAULT VALUES RETURNING id")
        sealed = seal_provider_key(PRIVATE_KEY.public_key(), workspace, provider, PROVIDER_KEY)
        provider_key = await connection.fetchval(
            "INSERT INTO provider_keys (workspace_id, provider, encrypted_key) "
            "VALUES ($1, $2, $3) RETURNING id",
            workspace,
            provider,
            sealed,
        )
        await connection.execute(
            "INSERT INTO budgets (provider_key_id, workspace_id, cap_nanos) VALUES ($1, $2, $3)",
            provider_key,
            workspace,
            cap,
        )
        gateway_key = "fake-" + secrets.token_urlsafe(32)
        await connection.execute(
            "INSERT INTO gateway_keys (workspace_id, name, key_hash) VALUES ($1, 'my app', $2)",
            workspace,
            hash_gateway_key(gateway_key),
        )
        return Customer(workspace, provider_key, gateway_key)
    finally:
        await connection.close()


def add_customer(
    url: str, cap: int, models: tuple[str, ...] = ("m",), provider: str = "openai"
) -> Customer:
    return asyncio.run(_add(url, cap, models, provider))


def query(url: str, sql: str, *values) -> dict:
    async def fetch() -> dict:
        connection = await asyncpg.connect(url)
        try:
            row = await connection.fetchrow(sql, *values)
            return dict(row) if row else {}
        finally:
            await connection.close()

    return asyncio.run(fetch())


def budget(url: str, customer: Customer) -> dict:
    return query(url, "SELECT * FROM budgets WHERE provider_key_id = $1", customer.provider_key)


def gateway_settings(database_url: str, provider: str) -> dict[str, str]:
    return {
        "LLM_GATEWAY_DATABASE_URL": database_url,
        "LLM_GATEWAY_DECRYPTION_KEY": private_key_text(PRIVATE_KEY),
        "PRETEND_PROVIDER": provider,
    }
