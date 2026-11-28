"""Build the static web app into apps/web/dist, and optionally serve it.

    uv run apps/web/build.py            # build
    uv run apps/web/build.py --serve    # build, then serve on http://localhost:8000

The output is plain files: host it anywhere that serves static sites.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import shutil
import subprocess
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DIST = HERE / "dist"


def build(out: Path = DIST) -> Path:
    """Write the site to ``out`` (replacing it) and return the wheel's path."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    subprocess.run(
        ["uv", "build", "--package", "pycorr", "--wheel", "--out-dir", str(out), "--quiet"],
        cwd=REPO,
        check=True,
    )
    wheels = list(out.glob("pycorr-*.whl"))
    if len(wheels) != 1:
        raise RuntimeError(f"expected one pycorr wheel in {out}, found {len(wheels)}")
    # uv build leaves a .gitignore in the output directory; the site does not need it.
    (out / ".gitignore").unlink(missing_ok=True)
    for source in (HERE / "site").iterdir():
        shutil.copy2(source, out / source.name)
    shutil.copy2(HERE / "py" / "bridge.py", out / "bridge.py")
    (out / "config.json").write_text(json.dumps({"wheel": wheels[0].name}) + "\n")
    _version_assets(out)
    return wheels[0]


# Files the pages load by a fixed name. Hosts such as GitHub Pages let browsers
# reuse them for minutes, so after a deploy a page could get the old styles or
# script. A hash of the content in the URL makes every change a new URL.
VERSIONED = ("style.css", "app.js")


def _version_assets(out: Path) -> None:
    stamps = {
        name: hashlib.sha256((out / name).read_bytes()).hexdigest()[:10] for name in VERSIONED
    }
    for page in out.glob("*.html"):
        html = page.read_text()
        for name, stamp in stamps.items():
            html = html.replace(f'href="{name}"', f'href="{name}?v={stamp}"')
            html = html.replace(f'src="{name}"', f'src="{name}?v={stamp}"')
        page.write_text(html)


class _NoCacheHandler(SimpleHTTPRequestHandler):
    """Makes the browser recheck every file, so a rebuild shows up on reload."""

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def serve(directory: Path, port: int) -> None:
    handler = functools.partial(_NoCacheHandler, directory=str(directory))
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        print(f"Serving {directory} at http://localhost:{port} (Ctrl+C to stop)")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--serve", action="store_true", help="serve the site after building")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    wheel = build()
    print(f"Built {DIST.relative_to(REPO)} with {wheel.name}")
    if args.serve:
        serve(DIST, args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
