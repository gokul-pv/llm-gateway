# What happens when something fails

Rule: **when we are not sure that a call is allowed and affordable, we refuse it.**
A refused call is annoying. An uncapped one can cost real money.

"Tested" means in the product, against a pretend provider. "Experiment" means tested only there.

| What fails | What the gateway does | What the caller sees | Status |
|---|---|---|---|
| Provider is overloaded or fails **before** the first piece of the answer | Tries the backup the user chose, once. No backup: stops ([rules](../decisions/0011-failover.md)) | The answer and who gave it, or a clear error | Planned, M3 |
| Provider rejects the request or the key | Does not switch, because that would hide the problem | A clear error | Planned, M2 |
| The audit log cannot be written | Undoes the change to the key, cap or backup | An error; nothing changed | Planned, M1 |
| Provider fails **in the middle** of a stream | Does not retry: the caller already has part of an answer | An error event and no `[DONE]`; OpenAI's library raises an error | Tested |
| Caller leaves mid-stream | Closes the provider call and charges the full reservation | - | Tested |
| Gateway crashes mid-call | The reservation stays and counts against the cap. After 15 minutes it is charged in full | Broken connection | Tested, except the charge after 15 minutes (experiment) |
| Postgres is down | Refuses all calls. The cap cannot be checked | 503 with "try again" | Tested |
| Key service is down | Uses keys already in memory for up to 5 minutes, then refuses | Nothing, then 503 | Planned, M6. There is no key service before that |
| Provider is slow | Gives up after a time limit for each phase | 504 | Built, not tested |
| A model has no known price | Refuses it on a paid key | An error naming the model | Tested |
| A new version is being rolled out | Old copies take no new calls and finish open ones | Nothing | Planned, M6 |

## Two details that are easy to miss

**Silence can break a stream.** A model may think for a long time without sending
anything. AWS's load balancer closes a connection after 60 silent seconds by default
([idle timeout](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/edit-load-balancer-attributes.html),
checked 2026-12-28). The gateway will send a small comment line every 15 seconds.
Clients ignore these.

**A failed call may still cost money.** If the connection breaks after sending, we
cannot know whether the provider billed it, so we charge it. If the connection was
never opened, nothing was sent and the reservation is released. The gateway does
not make this distinction yet and charges both. That is task M3.4.

## Redis

The first version does not use Redis, so it cannot fail. [Decision 4](../decisions/0004-postgres-before-redis.md)
says when to add it. If we do, Postgres stays the source of truth for money.
