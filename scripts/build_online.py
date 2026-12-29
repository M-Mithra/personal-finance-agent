"""Build the online version: a static site that runs the whole app in the browser.

Output (``dist/online/`` by default) can be put on any static host::

    index.html, assets/     the page, built with ``vite build --mode online``
    online-worker.js        starts Python and answers the page's requests
    app.zip                 this package, pypdf and the synthetic sample data
    pyodide/                Python for the browser (downloaded, checksum verified)

Only the synthetic samples listed below are included. Usage::

    uv run python scripts/build_online.py [--out DIR] [--pyodide pyodide.tgz] [--node PATH]

Needs Node.js 18+ with ``npm ci`` done in ``web/``. Without ``--pyodide`` it
downloads about 6 MB.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from build_skill import REPO, _bundle_pypdf

PYODIDE = "314.0.8"
PYODIDE_URL = f"https://registry.npmjs.org/pyodide/-/pyodide-{PYODIDE}.tgz"
PYODIDE_SHA512 = "74Wq1kXOC+CCEzAfxuRAO701nAcCMLjf8NrwvWpu8S41dVMXwXmLQ05dYB+F4e46AdnGo0oq7YHSVUpHsoarLQ=="
PYODIDE_FILES = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")
SAMPLES = ("transactions.csv", "tax_india_transactions.csv")
# Tells the browser to refuse anything that isn't one of the site's own files.
POLICY = ("default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; connect-src 'self'; "
          "style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; form-action 'none'; base-uri 'none'")


def app_archive() -> tuple[bytes, str]:
    """The Python side as a zip with fixed timestamps, and its third-party notices."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        shutil.copytree(REPO / "src" / "personal_finance_agent", root / "lib" / "personal_finance_agent",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "static"))
        (root / "data" / "sample").mkdir(parents=True)
        for name in SAMPLES:
            shutil.copy2(REPO / "data" / "sample" / name, root / "data" / "sample" / name)
        shutil.copytree(REPO / "examples" / "tax", root / "examples" / "tax",
                        ignore=shutil.ignore_patterns(".DS_Store"))
        _bundle_pypdf(root)
        notices = (root / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
                info = zipfile.ZipInfo(str(path.relative_to(root)))
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, path.read_bytes())
        return buffer.getvalue(), notices


def pyodide_files(source: Path | None) -> dict[str, bytes]:
    if source:
        data = source.read_bytes()
    else:
        with urllib.request.urlopen(PYODIDE_URL, timeout=120) as response:
            data = response.read()
    if base64.b64encode(hashlib.sha512(data).digest()).decode() != PYODIDE_SHA512:
        raise SystemExit("the Pyodide download does not match its expected checksum")
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        return {name: archive.extractfile(f"package/{name}").read() for name in PYODIDE_FILES}


def build(out: Path, pyodide: Path | None = None, node: str = "node") -> None:
    out = out.resolve()
    if out.exists() and any(out.iterdir()) and not (out / "online-worker.js").is_file():
        raise SystemExit(f"{out} holds something else; choose another folder")
    runtime = pyodide_files(pyodide)
    archive, notices = app_archive()
    worker = (REPO / "web" / "online" / "worker.js").read_text(encoding="utf-8")
    build_id = hashlib.sha256(archive + worker.encode() + PYODIDE.encode()).hexdigest()[:12]

    subprocess.run([node, "node_modules/vite/bin/vite.js", "build", "--mode", "online", "--base", "./",
                    "--outDir", str(out), "--emptyOutDir"],
                   cwd=REPO / "web", env={**os.environ, "VITE_BUILD": build_id}, check=True)
    index = out / "index.html"
    page = index.read_text(encoding="utf-8")
    marker = '<meta charset="UTF-8" />'
    if marker not in page:
        raise SystemExit("index.html has changed: nowhere to put the content security policy")
    index.write_text(page.replace(
        marker, f'{marker}\n    <meta http-equiv="Content-Security-Policy" content="{POLICY}" />'), encoding="utf-8")
    (out / "online-worker.js").write_text(worker.replace("__BUILD__", build_id), encoding="utf-8")
    (out / "app.zip").write_bytes(archive)
    (out / "pyodide").mkdir()
    for name, data in runtime.items():
        (out / "pyodide" / name).write_bytes(data)
    shutil.copy2(REPO / "LICENSE", out / "LICENSE.txt")
    (out / "THIRD_PARTY_NOTICES.md").write_text(
        notices.replace("This skill", "This site").replace("this skill", "this site")
        .replace("Location: `lib/pypdf/`", "Location: `app.zip`, `lib/pypdf/`")
        + f"\n## Pyodide {PYODIDE}\n\nLocation: `pyodide/`, unmodified. Source: https://github.com/pyodide/pyodide\n"
          "License: MPL-2.0 (https://www.mozilla.org/MPL/2.0/). It includes CPython (PSF License).\n",
        encoding="utf-8")
    (out / ".nojekyll").touch()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO / "dist" / "online", help="output folder")
    parser.add_argument("--pyodide", type=Path, help=f"an already downloaded pyodide-{PYODIDE}.tgz")
    parser.add_argument("--node", default="node", help="Node.js program to use")
    args = parser.parse_args()
    build(args.out, args.pyodide, args.node)
    print(f"online version: {args.out.resolve()}")


if __name__ == "__main__":
    main()
