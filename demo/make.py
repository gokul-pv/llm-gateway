"""Build the video: `uv run python -m demo.make`. See demo/README.md for the options."""

import argparse
import contextlib
import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import playwright
from playwright.sync_api import Browser, sync_playwright

from demo import runs
from demo.scenes import SCENES, numbers
from experiments.common.processes import free_port, stop, throwaway_postgres, wait_for_port

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "demo/out"
FPS = 30
IMAGE = "llm-gateway-video-browser"
VIDEO = (
    "-vf scale=out_color_matrix=bt709:out_range=tv,format=yuv420p -c:v libx264 -preset medium "
    "-crf 18 -threads 2 -colorspace bt709 -color_primaries bt709 -color_trc bt709"
).split()


def ffmpeg(*arguments: str | Path) -> list[str | Path]:
    program = shutil.which("ffmpeg")
    if not program:
        raise SystemExit("ffmpeg is not on the PATH")
    return ["nice", program, "-hide_banner", "-loglevel", "error", "-y", *arguments]


@contextlib.contextmanager
def open_browser(in_docker: bool) -> Iterator[Browser]:
    with sync_playwright() as p:
        if not in_docker:
            yield p.chromium.launch()
            return
        # The same browser, but with the libraries of a container. Only this computer can reach it.
        port = free_port()
        installed = Path(p.chromium.executable_path).parents[2]
        driver = (Path(playwright.__file__).parent / "driver/package/cli.js").resolve().parent
        name = f"{IMAGE}-{port}"
        command = [
            "docker",
            "run",
            "--rm",
            "--init",
            f"--name={name}",
            "--network=host",
            "--cpus=2",
            "--memory=2g",
        ]
        command += [f"--user={os.getuid()}:{os.getgid()}", "--env=HOME=/tmp"]
        command += [
            "--env=PLAYWRIGHT_BROWSERS_PATH=/browsers",
            f"--volume={installed}:/browsers:ro",
        ]
        command += [f"--volume={driver}:/driver:ro", f"--volume={ROOT}:{ROOT}:ro", IMAGE]
        command += ["node", "/driver/cli.js", "run-server", "--host=127.0.0.1", f"--port={port}"]
        server = subprocess.Popen(command, start_new_session=True)  # noqa: S603  our own words
        try:
            wait_for_port(port, server)
            yield p.chromium.connect(f"ws://127.0.0.1:{port}/")
        finally:
            # The browser server does not end when the docker command does.
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)  # noqa: S603, S607
            stop(server)


def draw(browser: Browser, name: str) -> None:
    """Move the scene's clock from picture to picture, so that no picture is ever late."""
    scene = SCENES[name]
    shots = OUT / "page/shots.json"
    data = {
        "scene": name,
        "captions": scene,
        "results": numbers(),
        "shots": json.loads(shots.read_text()) if name == "page" else [],
    }
    page = browser.new_page(viewport={"width": 1920, "height": 1080}, color_scheme="light")
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.goto((ROOT / "demo/scenes.html").as_uri())
    page.evaluate("data => show(data)", data)
    if problems:
        raise RuntimeError(f"{name}: {problems}")
    seconds = sum(length for _, length in scene)
    command = ffmpeg("-f", "image2pipe", "-framerate", str(FPS), "-c:v", "png", "-i", "-")
    with subprocess.Popen(  # noqa: S603  our own words
        [*command, *VIDEO, OUT / f"{name}.mp4"], stdin=subprocess.PIPE
    ) as encoder:
        assert encoder.stdin  # noqa: S101  for the type checker
        picture = b""
        for frame in range(round(seconds * FPS)):
            if page.evaluate("ms => seek(ms)", frame * 1000 / FPS):
                picture = page.screenshot()
            encoder.stdin.write(picture)
    page.close()
    if encoder.returncode:
        raise RuntimeError(f"ffmpeg failed for {name}")
    print(f"{name}: {seconds:.1f} s")


def join() -> None:
    missing = [name for name in SCENES if not (OUT / f"{name}.mp4").exists()]
    if missing:
        raise SystemExit(f"no rough cut yet, these scenes are missing: {', '.join(missing)}")
    parts = OUT / "scenes.txt"
    parts.write_text("".join(f"file '{name}.mp4'\n" for name in SCENES))
    film = OUT / "rough-cut.mp4"
    command = ffmpeg("-f", "concat", "-i", parts, "-c", "copy", "-movflags", "+faststart", film)
    subprocess.run(command, check=True)  # noqa: S603  our own words
    print(film)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenes", nargs="*", help=f"only these: {', '.join(SCENES)}")
    parser.add_argument("--measure", action="store_true", help="do the real runs again")
    parser.add_argument("--postgres", metavar="URL", help="a running test server, never a real one")
    parser.add_argument("--docker-browser", action="store_true", help="see demo/README.md")
    chosen = parser.parse_args()
    if unknown := set(chosen.scenes) - set(SCENES):
        parser.error(f"unknown scenes: {', '.join(sorted(unknown))}")
    names = chosen.scenes or list(SCENES)
    OUT.mkdir(exist_ok=True)
    film_page = "page" in names and (chosen.measure or not (OUT / "page/shots.json").exists())
    named = contextlib.nullcontext(chosen.postgres) if chosen.postgres else throwaway_postgres()
    with named if chosen.measure or film_page else contextlib.nullcontext("") as server:
        if chosen.measure:
            runs.run_cap(server)
            runs.run_backup(server)
        with open_browser(chosen.docker_browser) as browser:
            if film_page:
                runs.run_page(server, browser, OUT / "page")
            for name in names:
                draw(browser, name)
    join()


if __name__ == "__main__":
    main()
