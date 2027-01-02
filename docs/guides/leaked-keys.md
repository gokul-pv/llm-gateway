# A key has leaked

Cancel first, and look for the reason afterwards. The steps were practised on the test cluster with keys made for
that ([times](../../experiments/README.md#6-the-whole-gateway-in-a-cluster)).

## A gateway key (`llmgw_...`)

**What a thief can do:** make calls until the spending cap is reached. The provider key and the account stay safe.

1. Sign in, open **Apps** and cancel the key of that app. It is refused at the next call. A call that is already running goes to its end.
   You need the app's name: the page does not show which name belongs to the text of a key.
2. Make a new key and put it into the app.
3. Look at **Logs** for calls that are not yours. They cost money and count against the cap.

## A provider key

**What a thief can do:** use it directly at the provider. Our cap does not stop that.

1. Cancel it **at the provider**. We can only forget it.
2. Make a new one there and replace the old one on the page. Cap and spending stay.

## The decryption key of the gateway

**What a thief can do:** alone, nothing. Together with a copy of the database it opens **every** stored provider key of
every customer. So treat all of them as stolen if the database could have been copied too.

There is no way to keep the stored keys: they were locked for the old half. Everybody has to enter them again.

1. Make a new pair where nobody can read along: `uv run python -m backend.shared.keys`. It prints both halves.
2. Store them in the two Secrets: `LLM_GATEWAY_ENCRYPTION_KEY` in `llm-gateway-control`, `LLM_GATEWAY_DECRYPTION_KEY` in
   `llm-gateway-gateway`. Not as an argument of a command, because others on the machine can see those. **On AWS
   there is no command for this yet**: `deploy/aws/send-secrets.sh` makes a pair only the first time.
3. Start both programs again. A changed Secret alone does nothing:

   ```bash
   kubectl -n llm-gateway rollout restart deployment/control
   kubectl -n llm-gateway patch rollout gateway --type merge -p "{\"spec\":{\"restartAt\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}}"
   ```

   **Do not do this as a new version** (`helm upgrade` with a changed setting). Its check sees that no stored key
   opens, takes the version for a broken one, and brings the leaked key back within a minute.
4. Tell all customers to cancel their keys at the provider and to enter new ones. Until then their calls get 424
   `provider_key_unreadable`. Gateway keys, caps and spending stay. **We cannot send such a message yet**: the email
   addresses are in the table `users`.
5. Change the password of the database too if the copy came from there.
