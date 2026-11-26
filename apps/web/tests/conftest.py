import importlib.util
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1]


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def bridge():
    return load("pycorr_web_bridge", WEB / "py" / "bridge.py")


@pytest.fixture(scope="session")
def build_script():
    return load("pycorr_web_build", WEB / "build.py")
