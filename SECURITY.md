# Security

This project handles API keys that can spend real money. Please report problems
privately.

## Report a problem

Use **Security > Report a vulnerability** on the GitHub repository page. Do not
open a public issue. Leave real keys out of the report.

This project has no production release yet, so there is no supported version.
Our targets once there is one:

| Step | Target |
|---|---|
| First reply | 2 days |
| Fix for a problem that can expose keys or bypass login | 24 hours |
| Fix for other serious problems | 7 days |

The first target is short for a reason: attackers tried a LiteLLM login flaw about
[36 hours after it became public](docs/security/lessons-from-incidents.md#1-sql-injection-at-login).

## If a key leaks

Do the steps in this order. Deleting the file does not help, because the key is
still in the git history and may already have been copied.

1. **Cancel the key** at the provider, now.
2. Create a new key and put it in the secret store, not in a file.
3. Read the provider's usage page for calls you did not make.
4. Find out what else the key could reach, and cancel those keys too.
5. Only then remove it from the code and history.
6. Write down what happened and which check should have caught it.
