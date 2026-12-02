"""Deterministic compatibility plan resolution (layer L1)."""

from windex.resolver._engine import RESOLVER_VERSION, resolve, resolve_chain
from windex.resolver._errors import HostUnsupportedError, NoRunnerError, ResolveError

REQUIRES_CONTRACT = "^1.0"

__all__ = [
    "REQUIRES_CONTRACT",
    "RESOLVER_VERSION",
    "HostUnsupportedError",
    "NoRunnerError",
    "ResolveError",
    "resolve",
    "resolve_chain",
]
