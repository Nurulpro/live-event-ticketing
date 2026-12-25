from collections.abc import Sequence

from ticketing.engine.seating import Violation


class DomainError(Exception):
    """A refusal that the customer can read. The API layer turns it into a response."""

    def __init__(self, status: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra


class SeatsTaken(DomainError):
    def __init__(self, labels: Sequence[str]):
        verb = "is" if len(labels) == 1 else "are"
        super().__init__(409, "SEATS_TAKEN", f"{', '.join(labels)} {verb} already taken.", taken=list(labels))


class RuleViolations(DomainError):
    def __init__(self, violations: Sequence[Violation]):
        super().__init__(
            422,
            "RULE_VIOLATIONS",
            " ".join(v.message for v in violations),
            violations=[{"rule": v.rule, "seats": list(v.seats), "message": v.message} for v in violations],
        )
