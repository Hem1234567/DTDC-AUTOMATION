"""Shared control-flow exceptions."""
from __future__ import annotations


class RunCancelled(Exception):
    """Raised at a cooperative checkpoint after the user cancels."""


class RunBusy(Exception):
    """A run is already active."""


class RunNotFound(Exception):
    """No persisted run matched the requested id."""


class MappingRejected(Exception):
    """The user's mapping did not supply every required output column."""
