# Added delay, in milliseconds

100 calls per second, 3 runs of 3 s for each row, one gateway process. The range is the lowest and highest single run.

| Mode | Version | Added p50 | Added p99 | p99 range | Added p99 to first token | Gateway CPU per call | Failed |
|---|---|---|---|---|---|---|---|
| whole | direct (not a difference) | 1.87 | 6.17 | 3.84 to 27.31 | 6.16 | - | 0 |
| whole | shared | 1.08 | 0.93 | -1.39 to 1.42 | 0.93 | 1.81 | 0 |
| whole | shared_change_events | 1.06 | -0.47 | -1.28 to 0.48 | -0.47 | 1.69 | 0 |
| whole | aiohttp_shared | 0.90 | -0.16 | -1.07 to 2.19 | -0.17 | 1.02 | 0 |
| whole | openai_library | 1.70 | 0.31 | -0.31 to 3.20 | 0.31 | 2.36 | 0 |
| whole | new_client_each_call | 2.17 | 0.18 | -0.21 to 0.89 | 0.17 | 2.52 | 0 |
| stream | direct (not a difference) | 0.73 | 2.67 | 2.67 to 4.38 | 2.75 | - | 0 |
| stream | shared | 0.94 | 1.32 | 0.87 to 2.82 | 1.13 | 3.45 | 0 |
| stream | shared_change_events | 1.04 | 0.97 | 0.63 to 1.11 | 0.41 | 3.80 | 0 |
| stream | aiohttp_shared | 0.91 | 3.72 | 2.66 to 5.42 | 3.62 | 2.35 | 0 |
| stream | openai_library | 1.28 | 1.14 | 0.87 to 1.55 | 0.72 | 4.13 | 0 |
| stream | new_client_each_call | 1.94 | 2.12 | 2.12 to 2.38 | 1.64 | 3.53 | 0 |
