"""Read once into one strict object, then pass only that object along."""

from pydantic import BaseModel, ConfigDict, ValidationError


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    model: str
    prompt: str


def handle(content_type: str, body: bytes) -> dict:
    if content_type.split(";")[0].strip().lower() != "application/json":
        raise PermissionError("only JSON is accepted")
    try:
        return ChatRequest.model_validate_json(body).model_dump()
    except ValidationError as problem:
        raise PermissionError("the request has missing or unknown fields") from problem
