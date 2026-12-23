"""Errors that are explained to the user instead of ending up in a stack trace."""


class UserFacingError(Exception):
    """Base class. The message is written for people and is passed on unchanged."""


class SettingsError(UserFacingError):
    """config.ini is missing, incomplete or contains a mistake."""


class InvalidInputError(UserFacingError):
    """Claude asked for something that doesn't exist or doesn't make sense."""


class ApiError(UserFacingError):
    """Hack'n'Plan refused a request or couldn't be reached."""


class ServerError(ApiError):
    """Hack'n'Plan had a problem of its own. The request may have worked anyway."""


class NotFoundError(ApiError):
    """The requested item doesn't exist, or doesn't exist any more."""


class ConflictError(ApiError):
    """The request doesn't fit the current state: a tag is already set, for example."""


class UnreadableFileError(UserFacingError):
    """An attached file can't be shown to Claude."""
