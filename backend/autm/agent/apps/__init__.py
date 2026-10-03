"""App adapters: each app's own scripting / URL schemes, tried before any clicking."""

from .base import AppAdapter, Ctx, Intent
from .browser import BROWSERS
from .music import MUSIC
from .notes import NOTES
from .spotify import SPOTIFY
from .system import SYSTEM

ADAPTERS: list[AppAdapter] = [SPOTIFY, MUSIC, *BROWSERS, NOTES, SYSTEM]

__all__ = ["ADAPTERS", "AppAdapter", "Ctx", "Intent"]
