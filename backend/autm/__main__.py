"""Entry point: `python -m autm`. Swift passes AUTM_PORT / AUTM_TOKEN (and AUTM_PARENT_PID)."""

import asyncio
import logging
import os
import sys

from .guard import RedactFilter
from .server import Backend


def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactFilter())          # no secrets in logs (they end up in the macOS log)
    try:
        port = int(os.environ["AUTM_PORT"])
        token = os.environ["AUTM_TOKEN"]
    except (KeyError, ValueError):
        sys.exit("autm: AUTM_PORT and AUTM_TOKEN must be set (the app passes them when it launches the backend)")

    parent = int(os.environ.get("AUTM_PARENT_PID", "0")) or None
    backend = Backend(token=token, demo=os.environ.get("AUTM_DEMO") or None,
                      load_models=os.environ.get("AUTM_MODELS", "1") != "0")
    try:
        asyncio.run(backend.run(port, parent_pid=parent))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
