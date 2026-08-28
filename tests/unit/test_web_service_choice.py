"""When name-based routable detection finds nothing, setup should ask rather than
produce an unusable overlay.

ilha classifies a service as routable by name (WEB_SERVICE_NAMES). A project whose
app service is called ``django`` / ``rails`` / ``php`` / ``server`` therefore gets
`web: []` and an overlay with no Caddy labels — nothing reachable — and the only
question the user was asked was "continue with no routable service?".
"""

from unittest.mock import patch

import pytest
import yaml

from ilha.commands.setup import SetupManager
from ilha.utils.caddy_config import candidate_web_services


# The shape that motivated this: five services share one image/build, so no
# structural heuristic can safely tell the web front door from `migrate`.
DJANGO_COMPOSE = {
    "services": {
        "django": {"image": "app:latest", "command": ["gunicorn", "proj.wsgi"]},
        "migrate": {"image": "app:latest", "command": ["python", "manage.py", "migrate"]},
        "celery_worker": {"image": "app:latest", "command": ["celery", "worker"]},
        "db": {"image": "postgis/postgis:17-3.5-alpine"},
        "redis": {"image": "redis:7.4-alpine"},
    }
}


@pytest.fixture(autouse=True)
def mock_prerequisites():
    with patch("ilha.commands.setup.check_prerequisites", return_value=True):
        yield


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    # sort_keys=False: a real compose file preserves author order, and the
    # candidate list is offered in that order.
    (root / "docker-compose.yml").write_text(
        yaml.safe_dump(DJANGO_COMPOSE, sort_keys=False)
    )
    return root


def read_manifest(root):
    return yaml.safe_load((root / ".ilha" / "ilha.yml").read_text())


def test_candidates_exclude_infra_services():
    names = [n for n, _ in candidate_web_services(DJANGO_COMPOSE)]
    assert "django" in names
    assert "db" not in names, "database must not be offered as a web service"
    assert "redis" not in names, "broker must not be offered as a web service"


def test_candidates_empty_for_infra_only_compose():
    assert candidate_web_services({"services": {"db": {"image": "postgres:16"}}}) == []


def test_interactive_choice_is_written_to_manifest(project):
    """Picking option 1 (django) persists routing, so the overlay gets Caddy labels."""
    manager = SetupManager(project_root=project)
    with patch("ilha.commands.setup.prompt_user_input", return_value="1"), patch(
        "ilha.commands.setup.prompt_yes_no", return_value=True
    ):
        assert manager.setup_project(non_interactive=False) is True

    manifest = read_manifest(project)
    assert [(w["service"], w["port"]) for w in manifest["web"]] == [("django", 8000)]

    overlay = yaml.safe_load(
        (project / ".ilha" / "docker-compose.overlay.yml").read_text()
    )
    assert "caddy.proxy" in overlay["services"]["django"]["labels"]


def test_interactive_skip_leaves_routing_unset(project):
    manager = SetupManager(project_root=project)
    with patch("ilha.commands.setup.prompt_user_input", return_value="s"), patch(
        "ilha.commands.setup.prompt_yes_no", return_value=True
    ):
        assert manager.setup_project(non_interactive=False) is True

    assert read_manifest(project)["web"] == []


def test_invalid_choice_does_not_guess(project):
    """A bad answer must leave routing unset rather than fall back to a guess."""
    manager = SetupManager(project_root=project)
    with patch("ilha.commands.setup.prompt_user_input", return_value="99"), patch(
        "ilha.commands.setup.prompt_yes_no", return_value=True
    ):
        assert manager.setup_project(non_interactive=False) is True

    assert read_manifest(project)["web"] == []


def test_non_interactive_never_picks_for_you(project):
    """Automation must not silently route traffic to a guessed service."""
    manager = SetupManager(project_root=project)
    assert manager.setup_project(non_interactive=True) is True
    assert read_manifest(project)["web"] == []


def test_existing_name_based_detection_is_unchanged(tmp_path):
    """Projects that already worked must not be prompted at all."""
    root = tmp_path / "p2"
    root.mkdir()
    (root / "docker-compose.yml").write_text(
        yaml.safe_dump({"services": {"web": {"image": "nginx:alpine", "ports": ["8000:80"]}}})
    )
    manager = SetupManager(project_root=root)
    with patch(
        "ilha.commands.setup.prompt_user_input",
        side_effect=AssertionError("must not prompt when detection succeeds"),
    ):
        assert manager.setup_project(non_interactive=False) is True

    assert [w["service"] for w in read_manifest(root)["web"]] == ["web"]


def test_infra_excluded_by_name_when_image_is_templated():
    """A db service whose image is a templated registry ref must still be filtered.

    Real case: `image: ${STACK_IMAGE_REGISTRY:-ghcr.io/org}/proj-db:${TAG:-latest}`
    contains no recognisable 'postgres' token, so image sniffing alone offered the
    database as a candidate web service.
    """
    compose = {
        "services": {
            "db": {"image": "${STACK_IMAGE_REGISTRY:-ghcr.io/org}/proj-db:${TAG:-latest}"},
            "django": {"image": "app:latest"},
        }
    }
    names = [n for n, _ in candidate_web_services(compose)]
    assert names == ["django"]


def test_explicit_exclude_is_honoured():
    compose = {"services": {"api_gateway": {"image": "x"}, "django": {"image": "y"}}}
    names = [n for n, _ in candidate_web_services(compose, exclude=("api_gateway",))]
    assert names == ["django"]


def test_exclude_tolerates_none():
    """setup passes the footprint's db service, which may be None."""
    compose = {"services": {"django": {"image": "y"}}}
    assert [n for n, _ in candidate_web_services(compose, exclude=(None,))] == ["django"]


@pytest.mark.parametrize("restart_value", ["no", False])
def test_one_shot_services_are_not_offered(restart_value):
    """`restart: no` is the author declaring a run-once service.

    Unquoted `restart: no` parses as the boolean False, so both spellings count.
    """
    compose = {
        "services": {
            "django": {"image": "app"},
            "migrate": {"image": "app", "restart": restart_value},
        }
    }
    assert [n for n, _ in candidate_web_services(compose)] == ["django"]


def test_long_running_services_are_still_offered():
    compose = {
        "services": {
            "django": {"image": "app", "restart": "unless-stopped"},
            "worker": {"image": "app", "restart": "always"},
        }
    }
    assert [n for n, _ in candidate_web_services(compose)] == ["django", "worker"]
