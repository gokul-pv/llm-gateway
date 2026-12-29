"""Requests in OpenAI's format that we have to try with the real Gemini.

The recording command translates them with the gateway's own code. All texts are invented.
"""

from typing import Literal

from pydantic import BaseModel, Field


class Address(BaseModel):
    """Where something is picked up, delivered or billed"""

    recipient: str = Field(description="Full name of the person or company")
    street: str = Field(description="Street and house number")
    postal_code: str = Field(description="Postal code, as it is written in that country")
    city: str
    country: str = Field(description="Two letters, for example DE")


class Price(BaseModel):
    amount_cents: int = Field(description="Whole cents, without a decimal point", ge=0)
    currency: Literal["EUR", "USD", "GBP", "CHF"]


class Item(BaseModel):
    article_number: str = Field(description="As printed on the order, for example LAMP-0042")
    title: str = Field(description="Short name of the article")
    quantity: int = Field(ge=1, le=1000)
    unit_price: Price
    discount: Price | None = Field(description="Discount for one piece, or null")
    category: Literal["furniture", "lighting", "textiles", "kitchen", "garden", "other"]


class Delivery(BaseModel):
    method: Literal["standard", "express", "pickup"]
    destination: Address
    earliest_day: str = Field(description="First possible day, as YYYY-MM-DD")
    latest_day: str = Field(description="Last acceptable day, as YYYY-MM-DD")
    instructions: str | None = Field(description="What the driver must know, or null")


class Payment(BaseModel):
    method: Literal["card", "invoice", "bank_transfer"]
    billing_address: Address
    total: Price
    due_day: str | None = Field(description="Only for an invoice, as YYYY-MM-DD, or null")


class Order(BaseModel):
    """One order, read from the text of a customer"""

    order_number: str
    customer_kind: Literal["private", "business"]
    items: list[Item] = Field(description="Every article in the order", min_length=1)
    deliveries: list[Delivery] = Field(description="More than one if the order is split")
    payment: Payment
    sender: Address
    open_questions: list[str] = Field(description="What a person still has to ask the customer")


CITY = {"type": "string", "description": "Name of the city, for example Köln"}
DAY = {"type": "string", "description": "The day, as YYYY-MM-DD"}
ORDER = {"type": "string", "description": "Number of the order, for example A-1001"}
EMAIL = {"type": "string", "description": "Email address of the customer"}
TEXT = {"type": "string", "description": "The text, in the language of the customer"}
COUNT = {"type": "integer", "description": "How many, at least 1"}
TOOLS: dict[str, tuple[str, dict]] = {
    "get_weather": ("Current weather in one city", {"city": CITY}),
    "get_forecast": ("Weather forecast for one city and one day", {"city": CITY, "day": DAY}),
    "find_trains": ("Find trains between two cities", {"start": CITY, "end": CITY, "day": DAY}),
    "book_train": ("Book seats on a train", {"train": TEXT, "day": DAY, "seats": COUNT}),
    "find_hotels": ("Find hotels with free rooms", {"city": CITY, "day": DAY, "guests": COUNT}),
    "book_hotel": ("Book a room in a hotel", {"hotel": TEXT, "day": DAY, "nights": COUNT}),
    "get_order": ("Look up an order and its articles", {"order": ORDER}),
    "list_orders": ("List all orders of one customer", {"email": EMAIL}),
    "cancel_order": ("Cancel an order that was not sent yet", {"order": ORDER, "reason": TEXT}),
    "track_parcel": ("Show where the parcel of an order is", {"order": ORDER}),
    "change_delivery_day": ("Move a delivery to another day", {"order": ORDER, "day": DAY}),
    "start_return": ("Start the return of an order", {"order": ORDER, "reason": TEXT}),
    "get_refund": ("Show whether the money was paid back", {"order": ORDER}),
    "find_customer": ("Find a customer by email address", {"email": EMAIL}),
    "send_email": ("Send an email to a customer", {"email": EMAIL, "text": TEXT}),
    "write_note": ("Add an internal note to an order", {"order": ORDER, "text": TEXT}),
    "search_articles": ("Search the shop for articles", {"words": TEXT, "limit": COUNT}),
    "check_stock": ("Show how many pieces of an article are left", {"article": TEXT}),
    "translate": ("Translate a text into another language", {"text": TEXT, "language": TEXT}),
    "ask_a_person": ("Hand the conversation to a person of the support team", {"summary": TEXT}),
}


def tool(name: str) -> dict:
    description, fields = TOOLS[name]
    parameters = {"type": "object", "properties": fields, "required": list(fields)}
    function = {"name": name, "description": description, "parameters": parameters}
    return {"type": "function", "function": function}


def asked(*messages: dict, **more: object) -> dict:
    usual = {"model": "gemini/any", "max_tokens": 3000, "reasoning_effort": "minimal"}
    return usual | {"messages": list(messages)} | more


def user(text: str) -> dict:
    return {"role": "user", "content": text}


WEATHER_CALL = {
    "id": "call_1",
    "type": "function",
    "function": {"name": "get_weather", "arguments": '{"city": "Köln"}'},
}
# One part, defined once and used 25 times. Does Google count it once, or each time?
STATION = {
    "type": "object",
    "description": "One station of a journey by train, as printed on the ticket",
    "properties": {
        "city": {"type": "string", "description": "Name of the city, for example Köln"},
        "arrival": {"type": "string", "description": "Time of the arrival, as HH:MM"},
        "departure": {"type": "string", "description": "Time of the departure, as HH:MM"},
        "platform": {"type": "integer", "description": "Number of the platform"},
    },
    "required": ["city"],
}
JOURNEY = {
    "type": "object",
    "properties": {f"s{number}": {"$ref": "#/$defs/station"} for number in range(1, 26)},
    "required": ["s1"],
    "$defs": {"station": STATION},
}
REQUESTS = {
    "sent_plain": asked(user("What colour is a ripe banana? Answer in one sentence.")),
    # As from an app that lost the signature, or began with another provider.
    "sent_tool_without_signature": asked(
        user("Use the tool: how is the weather in Köln?"),
        {"role": "assistant", "content": None, "tool_calls": [WEATHER_CALL]},
        {"role": "tool", "tool_call_id": "call_1", "content": "18 degrees, light rain ☔"},
        tools=[tool("get_weather")],
    ),
    "sent_repeated_schema": asked(
        user("Invent a journey by train that starts in Köln. Fill in only s1 and s2."),
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "journey", "schema": JOURNEY},
        },
    ),
    "sent_large_schema": asked(
        user("Invent one short order for a lamp and two chairs, sent to Köln."),
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "order", "schema": Order.model_json_schema()},
        },
    ),
    "sent_many_tools": asked(
        user("Use one tool: how is the weather in Köln?"), tools=[tool(name) for name in TOOLS]
    ),
    "sent_json_object": asked(
        user("Invent a person for a fairy tale. Answer in JSON with a name and an age."),
        response_format={"type": "json_object"},
    ),
}
