"""A variable the compose file already defaults is not a blocking config error.

`validate_env` saw only a flat merged env dict, so it could not tell that compose
declares ``${POSTGRES_USER:-postgres}``. Projects that legitimately rely on
compose-level defaults were told they had blocking errors they did not have —
three of them, for a stack that starts perfectly well.
"""

import pytest

from ilha.config.env_schema import validate_env
from ilha.utils.compose_yaml import compose_vars_with_defaults


class _Footprint:
    has_django = True
    has_postgres = True


COMPOSE_WITH_DEFAULTS = {
    "services": {
        "db": {
            "image": "postgres:16",
            "environment": {
                "POSTGRES_USER": "${POSTGRES_USER:-postgres}",
                "POSTGRES_PASSWORD": "${POSTGRES_PASSWORD:-himalayancarrot}",
                "POSTGRES_DB": "${POSTGRES_DB:-postgres}",
            },
        }
    }
}


def test_extractor_matches_both_default_forms():
    found = compose_vars_with_defaults(
        {"a": "${COLON_DASH:-x}", "b": "${BARE_DASH-y}"}
    )
    assert found == {"COLON_DASH", "BARE_DASH"}


def test_extractor_ignores_vars_without_a_default():
    """${NAME} and ${NAME:?err} do not make compose substitute anything."""
    found = compose_vars_with_defaults({"a": "${PLAIN}", "b": "${REQUIRED:?boom}"})
    assert found == set()


def test_extractor_walks_nested_structures():
    assert "DEEP" in compose_vars_with_defaults(
        {"services": {"web": {"command": ["sh", "-c", "echo ${DEEP:-1}"]}}}
    )


def test_missing_var_is_an_error_without_a_compose_default():
    issues = {i.key: i for i in validate_env({}, _Footprint())}
    assert issues["POSTGRES_USER"].severity == "error"


def test_missing_var_is_downgraded_when_compose_defaults_it():
    defaults = compose_vars_with_defaults(COMPOSE_WITH_DEFAULTS)
    issues = {i.key: i for i in validate_env({}, _Footprint(), defaults)}

    for key in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"):
        assert issues[key].severity == "warning", f"{key} should not block"

    assert not [i for i in issues.values() if i.severity == "error" and i.key.startswith("POSTGRES_")]


def test_explicitly_set_values_produce_no_issue_at_all():
    defaults = compose_vars_with_defaults(COMPOSE_WITH_DEFAULTS)
    merged = {
        "POSTGRES_USER": "tempu",
        "POSTGRES_PASSWORD": "s3cret",
        "POSTGRES_DB": "tempu_db",
    }
    keys = {i.key for i in validate_env(merged, _Footprint(), defaults)}
    assert not (keys & {"POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"})


def test_compose_defaults_do_not_excuse_forbidden_values():
    """Downgrading 'missing' must not weaken the forbidden-value check."""
    from ilha.config.settings import INSECURE_DEFAULT_SECRET_KEY

    issues = {
        i.key: i
        for i in validate_env(
            {"DJANGO_SECRET_KEY": INSECURE_DEFAULT_SECRET_KEY},
            _Footprint(),
            {"DJANGO_SECRET_KEY"},
        )
    }
    assert issues["DJANGO_SECRET_KEY"].severity == "error"
