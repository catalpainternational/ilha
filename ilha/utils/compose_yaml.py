"""YAML helpers for Docker Compose-specific tags."""

from __future__ import annotations

import re
from typing import Any, Iterable, List, Set, TypeVar

import yaml


T = TypeVar("T")

# Single source of truth for the compose files every ilha deploy targets: the
# user's base compose plus ilha's generated overlay. Previously this pair was
# duplicated in four places (slim_deploy_manager,
# remote_compose_probe, deploy_utils) — and had already drifted into a list in
# one place and a string in the others. Route all of them through here.
COMPOSE_FILES: tuple[str, ...] = ("docker-compose.yml", "docker-compose.overlay.yml")


def compose_flags_list() -> List[str]:
    """Return ``-f <file>`` flags as an argv list (for subprocess list form)."""
    flags: List[str] = []
    for name in COMPOSE_FILES:
        flags.extend(["-f", name])
    return flags


def compose_flags_str() -> str:
    """Return ``-f <file>`` flags as a single string (for remote shell commands)."""
    return " ".join(compose_flags_list())


class ComposeReset(list[T]):
    """Sequence rendered with Docker Compose's ``!reset`` tag."""


def compose_reset(values: Iterable[T] | None = None) -> ComposeReset[T]:
    """Return a list that Docker Compose treats as a reset override."""
    return ComposeReset(values or [])


def _construct_reset(loader: yaml.Loader, node: yaml.Node):
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node)
    return loader.construct_scalar(node)


def _represent_reset(dumper: yaml.Dumper, data: ComposeReset):
    return dumper.represent_sequence("!reset", list(data), flow_style=True)


def register_compose_yaml_tags() -> None:
    """Teach PyYAML the Docker Compose tags ilha emits."""
    for loader in (yaml.SafeLoader, yaml.FullLoader, yaml.Loader):
        loader.add_constructor("!reset", _construct_reset)

    for dumper in (yaml.SafeDumper, yaml.Dumper):
        dumper.add_representer(ComposeReset, _represent_reset)


register_compose_yaml_tags()


# ``${NAME:-default}`` and ``${NAME-default}`` both make compose substitute a
# fallback when NAME is unset. ``${NAME}`` and ``${NAME:?err}`` do not, so they
# are deliberately excluded.
_VAR_WITH_DEFAULT = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):?-")


def compose_vars_with_defaults(node: Any) -> Set[str]:
    """Names of env vars the compose file itself supplies a default for.

    Walks the parsed compose recursively. Used so validation does not report a
    variable as a blocking error when compose will substitute a value for it
    anyway — relying on compose-level defaults is a legitimate pattern.
    """
    found: Set[str] = set()
    if isinstance(node, str):
        found.update(_VAR_WITH_DEFAULT.findall(node))
    elif isinstance(node, dict):
        for key, value in node.items():
            found |= compose_vars_with_defaults(key)
            found |= compose_vars_with_defaults(value)
    elif isinstance(node, (list, tuple)):
        for item in node:
            found |= compose_vars_with_defaults(item)
    return found
