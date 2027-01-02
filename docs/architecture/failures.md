# What happens when something fails

Rule: **when we are not sure that a call is allowed and affordable, we refuse it.**
A refused call is annoying. An uncapped one can cost real money.

"Tested" means in the product, against a pretend provider. The most important rows were also tried
on a cluster [while streams were running](../../experiments/README.md#failures). "Experiment" means tested only there.

| What fails | What the gateway does | What the caller sees | Status |
|---|---|---|---|
| Provider is overloaded or fails **before** the first piece of the answer | Tries the backup the user chose, once. No backup: stops ([rules](../decisions/0011-failover.md)) | The answer and who gave it, or a clear error | Tested |
| Provider rejects the request | Does not switch, because that would hide the problem. Costs nothing if the provider says so in its documents (Gemini, OpenRouter), otherwise the full reservation ([why](../decisions/0019-prices-months-and-refusals.md)) | The provider's status and our own words, never the provider's text | Tested |
| Provider rejects the stored key, or the account has no credit left | The same. An unknown key (401) costs nothing at any provider | 424 or 402. [Why not the provider's status](#which-status-an-app-sees) | Tested |
| Gemini reports that its answer went wrong, for example a tool call that is not valid | Never shows it as complete. Charges the real cost if it is known, otherwise the full reservation | 502, or an error event in a stream | Tested, with invented answers |
| A schema for Gemini refers to itself, or its references stand for more than 10 MB | Refuses before anything is reserved ([why](../decisions/0015-gemini-translation.md)) | 400 | Tested |
| An app sends a Gemini tool call back without its signature | Sends Google's own word for "no signature" ([why](../decisions/0015-gemini-translation.md)) | Nothing | Tested; the real Gemini accepted it once |
| Something unexpected goes wrong inside the gateway | Charges the full reservation if there is one. Logs where it happened, without the error's text once a provider key is open | 500 | Tested |
| The audit log cannot be written | Undoes the change to the key, cap or backup | An error; nothing changed | Tested for gateway keys, provider keys and caps; built the same way for prices and backups |
| The backup fails too, or cannot be used | Stops. Each try has its own record and cost | The first error, with the reason why the backup did not help | Tested |
| Provider fails **in the middle** of a stream | Does not retry: the caller already has part of an answer | An error event and no `[DONE]`; OpenAI's library raises an error | Tested |
| Caller leaves mid-stream | Closes the provider call and charges the full reservation | - | Tested |
| Gateway crashes mid-call | The reservation stays and counts against the cap. After 15 minutes it is charged in full | Broken connection | Tested |
| Postgres is down | Refuses all calls. The cap cannot be checked | 503 with "try again" | Tested |
| Postgres fails **in the middle** of a call | Passes the answer on. The reservation stays and counts against the cap, and the log has the real cost | The answer | Tested |
| The real cost is higher than the reservation | Charges all of it, also above the cap. The next call is refused | The answer | Tested |
| AWS KMS refuses or does not answer **when a gateway starts** | This copy does not start, and says why. It gives up after about 20 seconds; Kubernetes tries again | Nothing, while other copies run | Tested with a pretend KMS |
| AWS KMS is down **later** | Nothing. The opened key is in memory, and no call asks KMS | Nothing | Tested: many requests, one question to KMS |
| A slow call ends after it was charged in full | Replaces that charge with the real cost | The answer | Tested |
| The month changes while a call runs | The call counts in the month in which it started. The new month begins at zero | Nothing | Tested |
| No connection to the provider | Releases the reservation, because nothing was sent | 502, or 504 after 10 seconds | Tested for 502 |
| Provider is slow | Gives up after a time limit for each phase: 10 seconds to connect, 300 seconds of silence. Charges the full reservation | 504, or an error event in a stream that has begun | Tested for silence; the limit to connect is built, not tested |
| On AWS: an answer without streaming is silent for more than 120 seconds | CloudFront cuts it. The gateway goes on and charges the real cost ([details](../guides/aws.md#a-silent-call-is-cut-after-120-seconds)) | 504 from CloudFront. OpenAI's library tries again, and each try costs money | From AWS's documents, not tested |
| One copy has 1,000 calls open at providers | Waits up to 10 seconds for a free connection, then refuses. Nothing was sent, so it releases the reservation. It does not try the backup, which would need the same connections | 503 `gateway_busy`; the library tries again | Tested with one connection |
| A request is larger than 2 MiB | Stops reading. Counts while reading, because a caller can leave out or falsify the size | 413 | Tested |
| A request does not arrive within 30 seconds | Closes the connection, so that slow callers cannot use them all up | 408 | Tested |
| Caller stays connected but stops reading a stream | After 60 seconds, closes the provider call and charges the full reservation | An answer without an end | Tested |
| One customer has 100 calls running in one gateway process | Refuses more until one ends | 429 `too_many_open_calls`; the library tries again | Tested |
| A provider answers with something that we cannot read | Does not pass it on, because it can contain the key. Charges the full reservation | 502, or an error event in a stream that has begun | Tested |
| An account is deleted while its calls run | Stops new calls of this customer, waits for those that are just being settled, then deletes. Running calls go to their end without a record | The answer, or an error | Tested |
| A provider key is removed, replaced or marked free while a call uses it | Finishes the call with the old key and charges it to the same budget | Nothing | Tested |
| A key marked free becomes paid at the moment a call starts | Sends nothing. A free call that is already running stays free | 409 `provider_key_changed`; the library tries again | Tested |
| A model has no known price | Refuses it on a paid key, until the user enters a price | An error naming the provider | Tested |
| Nobody takes the traces, or the port for numbers is taken | Drops what does not fit in memory, or goes on without numbers | Nothing | Tested |
| A new version is being rolled out | Old copies take no new calls and get 10 minutes to finish open ones ([how](../decisions/0027-how-a-new-version-goes-out.md)) | Nothing | Tested on a cluster: no stream of four minutes broke in nine updates |

## Two details that are easy to miss

**Silence can break a stream.** A model may think for a long time without sending
anything. On AWS, CloudFront closes the connection after 120 silent seconds, and the load balancer
after 310. We set both; the load balancer's default is 60 ([idle timeout](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/edit-load-balancer-attributes.html),
checked 2026-12-28). The gateway sends a small comment line every 15 seconds.
Clients ignore these.

**A failed call may still cost money.** If the connection breaks after sending, we
cannot know whether the provider billed it, so we charge it. If the connection was
never opened, nothing was sent and the reservation is released.

**The gateway cannot limit everything itself.** Its limits begin when the first lines of a
request, the headers, have arrived. Uvicorn, the web server that runs the gateway, has no
time limit for a caller who

- sends those first lines slowly,
- goes on sending a request that was already refused (the rest is thrown away), or
- does not take the last part of an answer. The call is over by then, but its connection
  stays open until the caller leaves.

The load balancer has to limit these (planned, M6).

## Which status an app sees

OpenAI's library tries again by itself after 408, 409, 429 and every status from 500
(version 3.74.1, checked 2026-12-28). Each try is a new call with its own reservation. So a
call that can never succeed gets a status that is not tried again:

| Status | Meaning | Tried again by the library |
|---|---|---|
| 400, 404, 405, 413, 415 | The request is wrong. The message names the field or the reason | No |
| 401 | The **gateway** key is wrong. Never used for a provider key | No |
| 402 | The spending cap is reached (`spending_cap_reached`), or the account at the provider has no credit left (`provider_credit_used_up`). OpenAI reports the second one as 429, but [says that trying again does not help](https://developers.openai.com/api/docs/guides/error-codes) (checked 2026-12-28) | No |
| 424 | Somebody has to repair something first: the stored provider key is rejected or cannot be read, or the provider gave an answer we do not understand, such as a redirect | No |
| Other 4xx and 5xx from the provider | Passed on as they are, with `Retry-After` if it is a plain number of seconds | Depends on the status |
| 408 | The request arrived too slowly. Nothing was sent to a provider | Yes |
| 409 | The provider key was changed at this moment. Nothing was sent to a provider | Yes |
| 500, 502, 503, 504 | A mistake in the gateway; no connection to the provider; no database, or the gateway is full; too slow | Yes |

## Redis

The first version does not use Redis, so it cannot fail. [Decision 4](../decisions/0004-postgres-before-redis.md)
says when to add it. If we do, Postgres stays the source of truth for money.
