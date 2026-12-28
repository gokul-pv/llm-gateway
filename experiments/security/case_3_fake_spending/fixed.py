"""Only the server decides who pays and how much. A refused call costs nothing."""


class Gateway:
    def __init__(self, keys: dict[str, str]):
        self.keys = keys
        self.spent: dict[str, int] = {}

    def handle(self, key: str, body: dict, tokens: int, nanos_per_token: int) -> int:
        account = self.keys.get(key)
        if account is None:
            return 401
        self.spent[account] = self.spent.get(account, 0) + tokens * nanos_per_token
        return 200
