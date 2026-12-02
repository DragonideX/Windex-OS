"""Resolver errors carrying the frozen ``RESOLVE_*`` codes."""

from windex.core.contracts import WindexError


class ResolveError(WindexError):
    """Base class for resolution failures."""

    code = "RESOLVE_HOST_UNSUPPORTED"


class HostUnsupportedError(ResolveError):
    """The host cannot run this application (``RESOLVE_HOST_UNSUPPORTED``)."""


class NoRunnerError(ResolveError):
    """No runner is available (``RESOLVE_NO_RUNNER``)."""

    code = "RESOLVE_NO_RUNNER"
