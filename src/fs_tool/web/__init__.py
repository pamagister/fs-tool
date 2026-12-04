"""Local, dependency-free web UI for fs-tool.

The package serves a single-page app and a small JSON API from the same
process using :class:`http.server.ThreadingHTTPServer`. It exposes the CLI
generically by introspecting the Typer/Click command tree and runs commands
through the real CLI code path.
"""

from __future__ import annotations

__all__ = ["__version__"]

from fs_tool import __version__  # noqa: E402
