"""What can go wrong with a model call, split by what the caller should do.

``retryable`` errors (a timeout, a 5xx, a 429 because a free-tier quota is
spent) go through the same backoff and dead-letter queue as a failed page
fetch; ``retry_after`` is a floor for the wait, like a site's Retry-After.
The others will fail the same way again, so retrying only wastes quota.
"""


class ModelError(Exception):
    retryable = False

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class ModelUnavailable(ModelError):
    """Timeout, connection error or 5xx: the provider may answer next time."""

    retryable = True


class ModelRateLimited(ModelUnavailable):
    """429: too many requests, or the day's free quota is spent."""


class ModelRequestError(ModelError):
    """The request itself is wrong (bad key, unknown model, missing key)."""


class InvalidModelOutput(ModelError):
    """The model answered, but not with the JSON we asked for.

    Not retried here: Phase 2 rejects and logs invalid output. ``raw`` keeps
    what the model said, for the rejection log.
    """

    def __init__(self, message: str, *, raw: str) -> None:
        super().__init__(message)
        self.raw = raw
