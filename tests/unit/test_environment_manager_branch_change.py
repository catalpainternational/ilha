"""env.ilha follows the branch a checkout is on.

A checkout that changes branch keeps the env.ilha written for the old one:
its containers answered at the old branch's domain while `list` and `up`
printed the new one. `up` now re-points what was generated for the old branch,
and leaves alone what someone set by hand.
"""
from functools import partial
from unittest.mock import patch

from ilha.config.settings import generate_env_compose_content
from ilha.core.environment_manager import EnvironmentManager
from ilha.utils.env_loader import parse_env_content, upsert_env_vars


def _worktree(tmp_path, written_for, *, has_django=False):
    env_file = tmp_path / ".ilha" / "env.ilha"
    env_file.parent.mkdir(parents=True)
    env_file.write_text(
        generate_env_compose_content(written_for, project_root=tmp_path, has_django=has_django)
        + "\n# kept\nCUSTOM=1\n"
    )
    return env_file


def _env(env_file):
    return parse_env_content(env_file.read_text())


def test_a_file_written_for_another_branch_follows_this_one(tmp_path):
    env_file = _worktree(tmp_path, "call-for-help-inbox")
    before = _env(env_file)

    EnvironmentManager(project_root=tmp_path).ensure_worktree_env_matches_branch(tmp_path, "master")

    after = _env(env_file)
    project = before["COMPOSE_PROJECT_NAME"].removesuffix("-call-for-help-inbox")
    assert after["SITE_DOMAIN"] == f"{project}-master.localhost"
    assert after["COMPOSE_PROJECT_NAME"] == f"{project}-master"
    assert env_file.read_text().splitlines()[0] == "# ilha environment configuration for master"
    # Networks already exist on the old subnets; everything else is the user's.
    assert after["ILHA_SUBNET_INTERNAL"] == before["ILHA_SUBNET_INTERNAL"]
    assert (after["CUSTOM"], after["PROJECT_ROOT"]) == ("1", before["PROJECT_ROOT"])
    assert "# kept" in env_file.read_text()


def test_a_domain_set_by_hand_is_kept(tmp_path):
    env_file = _worktree(tmp_path, "feature")
    upsert_env_vars(env_file, {"SITE_DOMAIN": "app.example.com"})
    before = env_file.read_text()

    EnvironmentManager(project_root=tmp_path).ensure_worktree_env_matches_branch(tmp_path, "master")

    assert env_file.read_text() == before


def test_a_file_for_this_branch_is_left_alone(tmp_path):
    env_file = _worktree(tmp_path, "master")
    before = env_file.read_text()

    EnvironmentManager(project_root=tmp_path).ensure_worktree_env_matches_branch(tmp_path, "master")

    assert env_file.read_text() == before


def test_a_sibling_edited_by_hand_survives_the_domain_moving(tmp_path):
    env_file = _worktree(tmp_path, "feature", has_django=True)
    upsert_env_vars(env_file, {"ALLOWED_HOSTS": "localhost,*.localhost,extra-host"})
    django = partial(generate_env_compose_content, has_django=True)

    with patch("ilha.core.environment_manager.generate_env_compose_content", django):
        EnvironmentManager(project_root=tmp_path).ensure_worktree_env_matches_branch(tmp_path, "master")

    after = _env(env_file)
    assert after["SITE_DOMAIN"].endswith("-master.localhost")
    assert after["CSRF_TRUSTED_ORIGINS"] == f"http://{after['SITE_DOMAIN']},https://{after['SITE_DOMAIN']}"
    assert after["ALLOWED_HOSTS"] == "localhost,*.localhost,extra-host"


def test_a_file_without_ilhas_header_is_not_guessed_at(tmp_path):
    env_file = tmp_path / ".ilha" / "env.ilha"
    env_file.parent.mkdir(parents=True)
    env_file.write_text("SITE_DOMAIN=whatever.localhost\n")

    EnvironmentManager(project_root=tmp_path).ensure_worktree_env_matches_branch(tmp_path, "master")

    assert env_file.read_text() == "SITE_DOMAIN=whatever.localhost\n"


def test_a_generated_list_with_an_entry_added_still_moves(tmp_path):
    # Seen on pivot: one container name appended to the generated ALLOWED_HOSTS
    # kept the whole list at the old branch, and Django refused the new domain.
    env_file = _worktree(tmp_path, "feature", has_django=True)
    hosts = _env(env_file)["ALLOWED_HOSTS"]
    upsert_env_vars(env_file, {"ALLOWED_HOSTS": hosts.replace(",web", ",extra-web,web")})
    django = partial(generate_env_compose_content, has_django=True)

    with patch("ilha.core.environment_manager.generate_env_compose_content", django):
        EnvironmentManager(project_root=tmp_path).ensure_worktree_env_matches_branch(tmp_path, "master")

    after = _env(env_file)["ALLOWED_HOSTS"].split(",")
    assert after[-1] == "extra-web"
    assert after[:-1] == parse_env_content(django("master", project_root=tmp_path))["ALLOWED_HOSTS"].split(",")
    assert not any("feature" in h for h in after)
