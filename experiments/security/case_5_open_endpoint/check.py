def check(code) -> None:
    for routes in (
        [{"path": "/admin"}],
        [{"path": "/admin", "auth": True}],
        [{"path": "/admin", "auth": "true"}],
    ):
        try:
            built = code.build(routes)
        except ValueError:
            continue  # refusing to start is safe
        assert built["/admin"]["needs_login"], f"{routes[0]} is open to everyone"
