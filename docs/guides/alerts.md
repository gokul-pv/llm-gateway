# Alerts, and what to do

The chart can bring its own monitoring (`monitoring.enabled=true`): Prometheus collects numbers, Grafana shows
them and decides on alerts, and Jaeger keeps traces, which show the steps of single calls. **No message is
sent.** Alerts show only in Grafana, until the owner chooses where messages should go.

Nothing here is open to the network, and nobody has to sign in. Reach the pages from your own computer:

```bash
kubectl -n monitoring port-forward service/grafana 3000    # http://localhost:3000, the dashboard
kubectl -n monitoring port-forward service/jaeger 16686    # http://localhost:16686, the traces
```

The dashboard shows each version of the gateway as a line of its own. So the first question is always: **is it only
the new version?** Then go back to the old one. The numbers are kept for two days and the newest 5000 traces in
memory. Both are lost when their pod restarts.

| Alert | When | How bad |
|---|---|---|
| [The database does not answer](#the-database-does-not-answer) | For 1 minute, for at least one copy | Those copies refuse all calls |
| [A copy of the gateway is gone](#a-copy-of-the-gateway-is-gone) | For 2 minutes | The others carry its calls |
| [The gateway itself fails calls](#the-gateway-itself-fails-calls) | More than 5% of the calls, for 5 minutes | Apps get errors |
| [The gateway makes calls slow](#the-gateway-makes-calls-slow) | More than 10 ms for one call in a hundred, for 10 minutes | Apps wait longer |
| [A call never finished](#a-call-never-finished-and-was-charged-in-full) | At least one in 15 minutes | Somebody may have paid too much |

If **all alerts show an error**, Prometheus does not answer. That says nothing about the gateway: look at the pod
`prometheus` first.

## The database does not answer

**Means:** a copy asked the database every 5 seconds and got no answer. The gateway cannot check a cap without it, so it
refuses calls with 503. That is on purpose.

**Look at:** "No database" on the dashboard. All copies: the database or the way to it. Only some: those copies or their machine.

**Do:**
1. Check that Postgres runs, has free disk space and free connections (`TooManyConnectionsError` in the gateway's log).
2. After a change of the password, the address or the network rules, undo that change.
3. Do not restart the gateway. It connects again by itself.

## A copy of the gateway is gone

**Means:** a copy that Kubernetes lists does not answer Prometheus, or there are fewer copies than the smallest
number in the chart (`gateway.copies`). A normal update or a change by the autoscaler does not set this off. While an old
copy finishes its streams, up to ten minutes, it still counts, so the alert can come later.

**Look at:** `kubectl -n llm-gateway get pods` and `kubectl -n llm-gateway describe pod <name>`.

**Do:**
1. `Pending`: no machine has room. Add one, or lower the number of copies.
2. `CrashLoopBackOff`: read `kubectl -n llm-gateway logs <name> --previous`. Often a setting is wrong or missing.
3. `OOMKilled`: it used too much memory. Raise its limit, and look for a reason in "Open streams".
4. Expect the last alert of this page about 15 minutes later: calls that ran in that copy have no end.

## The gateway itself fails calls

**Means:** calls end with our own mistake (cause `gateway`) or because of the database (cause `database`). Wrong
requests, used-up caps and errors of a provider do not count.

**Look at:** "Share of calls that the gateway failed, by version", then "Calls that failed, by cause". The log says where in our code it
happened, never with the text of a call.

**Do:**
1. Only the new version: stop the update, and the old version stays.
2. Cause `database`: see [above](#the-database-does-not-answer). If the database is fine, a query of the new version may be wrong.
3. Cause `gateway` in all versions: find the kind of error in the log, and repair it. With few calls, one broken request
   that an app repeats is enough for this alert.
4. The log says "all connections to providers are in use": a copy has 1,000 calls open. Start more copies.

## The gateway makes calls slow

**Means:** the gateway needs too long for its own work. The time in which it waits for a provider or for the
caller's request does not count ([exactly](../decisions/0025-telemetry.md)).

**Look at:** "Time to reserve money". If it rises too, it is the database. Otherwise open a slow call in Jaeger and see which
step is long.

**Do:**
1. The database: look for a busy processor or disk. Many calls with the *same* provider key also wait for each other.
2. The gateway: if its processors are busy, the autoscaler adds copies. At the largest number, raise `gateway.mostCopies`.
3. On a small test machine this alert can be normal.

## A call never finished and was charged in full

**Means:** the gateway sent a call and never wrote down how it ended. After 15 minutes the most it could cost was
charged, so that the cap holds. The customer may have paid too much.

**Look at:** whether a copy was gone or the database did not answer 15 to 30 minutes ago. The log has `could not settle`
with the call and its real cost, if that was known.

**Do:**
1. A copy or the database was gone: that explains it. Repair the reason.
2. Neither: a stream may have run longer than 15 minutes. Its real cost replaces the charge when it ends.
3. Otherwise it is a mistake of ours. Keep the log.

If Prometheus itself restarts, this alert can come back once for an old call.
