"""Entry point: `python -m autm`. Swift passes AUTM_PORT / AUTM_TOKEN (and AUTM_PARENT_PID)."""

import asyncio
import logging
import os
import sys

from .guard import RedactFilter
from .server import Backend


def main() -> None:
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format=fmt)
    try:                                           # a log that lasts: <data>/logs/autm.log, 10 MB x 10
        from logging.handlers import RotatingFileHandler

        from .actor.log import data_dir
        folder = data_dir() / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        file = RotatingFileHandler(folder / "autm.log", maxBytes=10 * 1024 * 1024, backupCount=10, encoding="utf-8")
        file.setFormatter(logging.Formatter(fmt))
        logging.getLogger().addHandler(file)
    except OSError as e:
        logging.getLogger("autm").warning("no log file: %s", e)
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactFilter())          # no secrets in logs (the macOS log or the file)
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
