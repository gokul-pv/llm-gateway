"""The cost and the account come from the request, even when login fails."""


class Gateway:
    def __init__(self, keys: dict[str, str]):
        self.keys = keys
        self.spent: dict[str, int] = {}

    def handle(self, key: str, body: dict, tokens: int, nanos_per_token: int) -> int:
        status = 200 if key in self.keys else 401
        account = body.get("user") or self.keys.get(key, "unknown")
        cost = body.get("cost", tokens * nanos_per_token if status == 200 else 0)
        self.spent[account] = self.spent.get(account, 0) + cost
        return status
