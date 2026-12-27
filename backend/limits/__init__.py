"""Qwen Lab 3 profile. Visual tokens are part of the input."""

INPUT = 3712
OUTPUT = 384
PER_DIAGNOSIS = 2 * (INPUT + OUTPUT)


class BudgetExceeded(ValueError):
    pass


def usage(counts):
    if not isinstance(counts, dict) or set(counts) != {
        "input_tokens",
        "output_tokens",
        "visual_tokens",
    }:
        raise BudgetExceeded
    i, o, v = (counts[k] for k in ("input_tokens", "output_tokens", "visual_tokens"))
    if not all(type(x) is int for x in (i, o, v)) or not (
        1 <= v <= i <= INPUT and 1 <= o <= OUTPUT
    ):
        raise BudgetExceeded
    return i + o
