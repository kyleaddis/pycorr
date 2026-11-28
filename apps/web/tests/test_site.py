"""Checks that the static files, the bridge and the build agree with each other."""

import json
import re
import zipfile
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
SITE = WEB / "site"


def test_pyodide_version_is_the_same_everywhere():
    html = (SITE / "index.html").read_text()
    js = (SITE / "app.js").read_text()
    versions = set(re.findall(r"pyodide/v([\d.]+)/full/", html + js))
    assert len(versions) == 1, versions


def test_page_loads_its_script_and_styles():
    html = (SITE / "index.html").read_text()
    assert 'src="app.js"' in html and 'href="style.css"' in html


def test_app_calls_only_functions_the_bridge_defines(bridge):
    js = (SITE / "app.js").read_text()
    called = set(re.findall(r"bridge\.(\w+)\(", js))
    assert called == {"catalog", "run", "compare", "polarization"}
    assert all(callable(getattr(bridge, name)) for name in called)


def test_every_element_the_script_uses_exists():
    html = (SITE / "index.html").read_text()
    js = (SITE / "app.js").read_text()
    used = set(re.findall(r'\$\("([\w-]+)"\)', js))
    defined = set(re.findall(r'id="([\w-]+)"', html))
    assert used - defined == set()


def test_build_writes_a_complete_site(build_script, tmp_path):
    out = tmp_path / "dist"
    wheel = build_script.build(out)
    names = {p.name for p in out.iterdir()}
    assert {"index.html", "app.js", "style.css", "bridge.py", "config.json", wheel.name} <= names
    assert ".gitignore" not in names
    # Every page loads the styles and script by a URL that changes with their content.
    for page in ("index.html", "sources.html"):
        html = (out / page).read_text()
        assert re.search(r'href="style\.css\?v=[0-9a-f]{10}"', html), page
        assert 'href="style.css"' not in html and 'src="app.js"' not in html
    assert re.search(r'src="app\.js\?v=[0-9a-f]{10}"', (out / "index.html").read_text())
    assert json.loads((out / "config.json").read_text()) == {"wheel": wheel.name}
    with zipfile.ZipFile(wheel) as archive:
        assert "pycorr/__init__.py" in archive.namelist()
        assert "pycorr/data/validation.toml" in archive.namelist()


def test_sources_page_is_linked_and_cites_every_validation_source():
    html = (SITE / "index.html").read_text()
    assert 'href="sources.html"' in html
    sources = (SITE / "sources.html").read_text()
    links = set(re.findall(r'href="(https://[^"]+)"', sources))
    toml = (WEB.parents[1] / "packages/pycorr/src/pycorr/data/validation.toml").read_text()
    used = set(re.findall(r'^url = "([^"]+)"', toml, re.MULTILINE))
    # A link to a project's home covers links to files inside it.
    missing = {url for url in used if not any(url.startswith(link) for link in links)}
    assert missing == set()
