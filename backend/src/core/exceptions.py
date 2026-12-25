class ServiceError(Exception):
    """Base class for errors the router layer maps onto HTTP responses."""


class ConflictError(ServiceError):
    """A unique field (username, email, group name) is already taken."""


class UnknownReferenceError(ServiceError):
    """A referenced resource does not exist."""


class ValidationError(ServiceError):
    """Submitted data failed domain validation (bad column config, record value, etc.)."""


class PermissionDeniedError(ServiceError):
    """The caller lacks the required permission on a resource (maps to 403)."""


class InvalidCredentialsError(ServiceError):
    """No account has that username or email, or the password does not match.

    ``aliases`` names every spelling of the account when there *was* one — its
    username and its email — so the login throttle can charge the failure to all of
    them. Empty when nothing matched: there is no account to protect, only the string
    that was typed.
    """

    def __init__(self, message: str, aliases: tuple[str, ...] = ()):
        super().__init__(message)
        self.aliases = aliases


class InactiveUserError(ServiceError):
    """The credentials were valid but the account is deactivated."""


class InvalidRefreshTokenError(ServiceError):
    """The refresh token is unknown, revoked, or expired."""
