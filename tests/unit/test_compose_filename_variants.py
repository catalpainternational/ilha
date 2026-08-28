"""A project may name its base compose file any of the four names the Compose
Specification allows. ilha must resolve all of them everywhere.

Regression: ``ilha setup`` discovered ``compose.yaml`` via ``find_compose_files``
and wrote a correct overlay, but every runtime path hardcoded
``docker-compose.yml``. A project using the modern (Docker-preferred) spelling
would therefore set up cleanly and then fail on every subsequent command.
"""

from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from ilha.commands.setup import SetupManager
from ilha.utils.file_utils import COMPOSE_BASE_NAMES, find_compose_files
from ilha.utils.path_utils import compose_files_for_invocation, find_base_compose


COMPOSE_BODY = {
    "services": {"web": {"image": "nginx:alpine", "ports": ["8000:80"]}},
}


@pytest.fixture(autouse=True)
def mock_prerequisites():
    with patch("ilha.commands.setup.check_prerequisites", return_value=True):
        yield


@pytest.mark.parametrize("name", COMPOSE_BASE_NAMES)
def test_find_base_compose_accepts_every_spec_name(tmp_path, name):
    (tmp_path / name).write_text(yaml.safe_dump(COMPOSE_BODY))
    found = find_base_compose(tmp_path)
    assert found is not None, f"{name} was not discovered"
    assert found.name == name


def test_find_base_compose_returns_none_when_absent(tmp_path):
    assert find_base_compose(tmp_path) is None


def test_find_base_compose_follows_priority_order(tmp_path):
    """With several present, resolution matches find_compose_files' documented order."""
    for name in COMPOSE_BASE_NAMES:
        (tmp_path / name).write_text(yaml.safe_dump(COMPOSE_BODY))
    assert find_base_compose(tmp_path) == find_compose_files(tmp_path)[0]
    assert find_base_compose(tmp_path).name == COMPOSE_BASE_NAMES[0]


@pytest.mark.parametrize("name", COMPOSE_BASE_NAMES)
def test_compose_files_for_invocation_resolves_every_name(tmp_path, name):
    (tmp_path / name).write_text(yaml.safe_dump(COMPOSE_BODY))
    ilha_dir = tmp_path / ".ilha"
    ilha_dir.mkdir()
    (ilha_dir / "docker-compose.overlay.yml").write_text("services: {}\n")

    base, overlay = compose_files_for_invocation(tmp_path)

    assert base is not None, f"runtime could not resolve {name}"
    assert base.name == name
    assert overlay is not None


def test_setup_and_runtime_agree_on_modern_compose_name(tmp_path):
    """The asymmetry itself: whatever setup accepts, the runtime must also resolve."""
    root = tmp_path / "proj"
    root.mkdir()
    (root / "compose.yaml").write_text(yaml.safe_dump(COMPOSE_BODY))

    manager = SetupManager(project_root=root)
    with patch(
        "ilha.utils.file_utils.prompt_compose_file_choice", side_effect=lambda f: f[0]
    ):
        assert manager.setup_project(non_interactive=True) is True

    assert (root / ".ilha" / "docker-compose.overlay.yml").exists()

    base, overlay = compose_files_for_invocation(root)
    assert base is not None and base.name == "compose.yaml"
    assert overlay is not None
