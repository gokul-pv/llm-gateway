# The video

A rough cut of about 100 seconds, made only by scripts. The gateway and the web page in it are the real
ones. The providers and GitHub are pretend ones, and the user, Ann, is invented.

## Build it

You need `ffmpeg` on the `PATH`, the [built web page](../docs/guides/setup.md#run-the-backend), and the
[test browser and PostgreSQL](../docs/guides/setup.md#steps). It takes about four minutes.

```bash
uv run python -m demo.make                    # everything, to demo/out/rough-cut.mp4
uv run python -m demo.make cap title          # only these scenes, then joins all again
uv run python -m demo.make page --measure     # do the real runs again first
```

- `--postgres URL` uses a running test server instead of starting one. The runs make a new database and a
  database user with random names there, and remove only those. Never name a production server.
- `--docker-browser` is for a computer without the libraries that Chromium needs. The same browser then
  runs in a container. Make its image once:

  ```bash
  docker build -t llm-gateway-video-browser - < demo/browser.Dockerfile
  ```

## What is where

| File | Holds |
|---|---|
| `scenes.py` | The order of the scenes, their captions and their length |
| `scenes.html` | The pictures. Colours and fonts come from `frontend/` |
| `runs.py` | The real runs: 40 calls at once, a provider that is switched off, and the web page |
| `results/` | What the runs measured. **Scenes take numbers only from here and from `experiments/`.** Without a file they say "not measured yet" |
| `make.py` | Draws each scene picture by picture, and joins them |

A caption that is too long for its time stops the build: at most 15 characters a second.

## Replace a placeholder

Four scenes and one line of the numbers wait for work that is not finished: `trace`, `rollback`, `unsigned`,
`removed`, and AWS in `numbers`. A name in `scenes.py` without a `<section>` in `scenes.html` is drawn as a
placeholder. So add a section with that name, and change the caption in `scenes.py`.

## What the numbers do not prove

- The provider is a pretend one with its own bill, so no real provider's bill is compared.
- `cap.json` and `backup.json` are one run each on one shared server. The times in them are no speed test.
- The added time comes from an [older test on a laptop](../experiments/README.md#1-delay), without database,
  encryption or a real network.
