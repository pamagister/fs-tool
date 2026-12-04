"""Enable ``python -m fs_tool.web`` to start the web UI."""

from __future__ import annotations

import sys

from fs_tool.web.server import run_server

if __name__ == "__main__":
    sys.exit(run_server())
