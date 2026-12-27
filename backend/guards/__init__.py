"""Only an ordered trace and classification labels may cross the host boundary."""

from ..limits import PER_DIAGNOSIS, BudgetExceeded, usage
from ..models import LABELS

STAGES = ("original", "segmentation", "crop")


class InvalidEvent(ValueError):
    pass


class Stream:
    def __init__(self):
        self.steps = []
        self.counts = {}

    def accept(self, event):
        if not isinstance(event, dict):
            raise InvalidEvent
        if set(event) == {"stage"}:
            n = len(self.steps)
            if n >= len(STAGES) or event["stage"] != STAGES[n]:
                raise InvalidEvent
            self.steps.append(event["stage"])
            return
        if set(event) == {"usage"}:
            if not self.steps or self.steps[-1] not in ("original", "crop"):
                raise InvalidEvent
            step = self.steps[-1]
            if step in self.counts:
                raise InvalidEvent
            total = usage(event["usage"])
            if total + sum(usage(c) for c in self.counts.values()) > PER_DIAGNOSIS:
                raise BudgetExceeded
            self.counts[step] = event["usage"]
            return
        if not self.steps or set(event) not in (
            {"first", "second"},
            {"first", "second", "failed_stage"},
        ):
            raise InvalidEvent
        first, second, failed = event["first"], event["second"], event.get("failed_stage")
        for label in (first, second):
            if label is not None and (not isinstance(label, str) or label not in LABELS):
                raise InvalidEvent
        if first is None or (second is not None and self.steps[-1] != "crop"):
            raise InvalidEvent
        if failed is not None:
            if (
                failed not in ("segmentation", "crop")
                or failed != self.steps[-1]
                or second is not None
            ):
                raise InvalidEvent
            return first, None, failed
        return first, second
