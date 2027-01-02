"""How large a request may be and how long each phase of a call may take.

Without them, a few callers could use up the gateway's memory or connections. The limit for
the database is in ledger.py.
"""

# About half a million tokens of English. Reading the worst request of this size kept the
# gateway busy for about a quarter of a second in our measurement.
MAX_BODY_BYTES = 2 * 1024 * 1024

# Calls of one customer that are running at the same time in one gateway process. The rest of its
# connections and memory stays for others.
OPEN_CALLS = 100

BODY_SECONDS = 30.0  # to receive the whole request
# Connections of one gateway process to all providers together. Each open call needs one.
PROVIDER_CONNECTIONS = 1000
CONNECT_SECONDS = 10.0  # to get a connection to the provider
# To wait for one of PROVIDER_CONNECTIONS, if all are in use. The caller hears nothing meanwhile,
# and its money is reserved. As long as for connecting: both are the time before anything is sent.
POOL_SECONDS = 10.0
PROVIDER_SEND_SECONDS = 30.0  # for the provider to take the next part of the request
PROVIDER_SILENCE_SECONDS = 300.0  # a model can think for minutes before it answers
CALLER_SECONDS = 60.0  # for the app to take the next part of a streamed answer
# In a silent stream, a line without meaning after this time. Many proxies close a connection
# that is silent for 30 or 60 seconds.
KEEP_ALIVE_SECONDS = 15.0
# A call without an end after this time belonged to a gateway that stopped. Its whole reservation is
# charged. If it was only slow, the real cost still replaces that later.
GIVE_UP_SECONDS = 900.0
LOOK_AGAIN_SECONDS = 60.0
