"""Custom exception hierarchy for the Automation Suite."""

from __future__ import annotations


class AutomationSuiteError(Exception):
    """Base exception for all application errors."""


class ValidationError(AutomationSuiteError):
    """Raised when user input or target state fails validation."""


class PathSafetyError(ValidationError):
    """Raised when a path violates boundary, symlink, or nesting safety rules."""


class FilenameValidationError(ValidationError):
    """Raised when a filename contains invalid characters or reserved names."""


class CollisionError(AutomationSuiteError):
    """Raised when a file operation would overwrite an existing file."""


class RollbackConflictError(AutomationSuiteError):
    """Raised when an undo/rollback cannot proceed safely due to a conflict."""


class TaskCancelledError(AutomationSuiteError):
    """Raised when a background task is cancelled by the user."""


class StorageError(AutomationSuiteError):
    """Raised when persistent database or settings operations fail."""
