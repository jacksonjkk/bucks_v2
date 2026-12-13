"""Pine-compatible indicator primitives used by the SMC engine.

These are intentionally small and explicit. Pine's `ta.*` functions have
specific seeding rules; the comments note the ones that matter for parity.
"""

from __future__ import annotations

from collections import deque
from typing import Iterable, Sequence


def sma(values: Sequence[float | None], length: int) -> list[float | None]:
    """Simple moving average. Returns None until `length` values exist."""

    if length <= 0:
        raise ValueError("length must be positive")
    out: list[float | None] = [None] * len(values)
    window: deque[float] = deque()
    total = 0.0
    for i, value in enumerate(values):
        if value is None:
            window.clear()
            total = 0.0
            continue
        window.append(float(value))
        total += float(value)
        if len(window) > length:
            total -= window.popleft()
        if len(window) == length:
            out[i] = total / length
    return out


def ema(values: Sequence[float | None], length: int) -> list[float | None]:
    """Exponential moving average, seeded with the first source value.

    Pine's ta.ema uses alpha = 2 / (length + 1) and ignores na values.
    """

    if length <= 0:
        raise ValueError("length must be positive")
    alpha = 2.0 / (length + 1.0)
    out: list[float | None] = [None] * len(values)
    previous: float | None = None
    for i, value in enumerate(values):
        if value is None:
            out[i] = previous
            continue
        current = float(value)
        previous = current if previous is None else alpha * current + (1.0 - alpha) * previous
        out[i] = previous
    return out


def rma(values: Sequence[float | None], length: int) -> list[float | None]:
    """Wilder smoothing, seeded with the SMA of the first length valid values."""

    if length <= 0:
        raise ValueError("length must be positive")
    alpha = 1.0 / length
    out: list[float | None] = [None] * len(values)
    previous: float | None = None
    seed: list[float] = []
    for i, value in enumerate(values):
        if value is None:
            out[i] = previous
            continue
        current = float(value)
        if previous is None:
            seed.append(current)
            if len(seed) == length:
                previous = sum(seed) / length
        else:
            previous = alpha * current + (1.0 - alpha) * previous
        out[i] = previous
    return out


def true_range(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
) -> list[float]:
    out: list[float] = []
    for i in range(len(closes)):
        if i == 0:
            out.append(float(highs[i] - lows[i]))
        else:
            out.append(
                max(
                    float(highs[i] - lows[i]),
                    abs(float(highs[i] - closes[i - 1])),
                    abs(float(lows[i] - closes[i - 1])),
                )
            )
    return out


def atr(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    length: int = 14,
) -> list[float | None]:
    return rma(true_range(highs, lows, closes), length)


def pivot_high(highs: Sequence[float], left: int, right: int) -> list[float | None]:
    """Pine ta.pivothigh: value appears on the confirmation bar (i).

    The pivot itself is at i - right. A pivot must be strictly higher than the
    bars on both sides.
    """

    out: list[float | None] = [None] * len(highs)
    for i in range(left + right, len(highs)):
        pivot = i - right
        value = float(highs[pivot])
        if all(value > float(highs[pivot - j]) for j in range(1, left + 1)) and all(
            value > float(highs[pivot + j]) for j in range(1, right + 1)
        ):
            out[i] = value
    return out


def pivot_low(lows: Sequence[float], left: int, right: int) -> list[float | None]:
    out: list[float | None] = [None] * len(lows)
    for i in range(left + right, len(lows)):
        pivot = i - right
        value = float(lows[pivot])
        if all(value < float(lows[pivot - j]) for j in range(1, left + 1)) and all(
            value < float(lows[pivot + j]) for j in range(1, right + 1)
        ):
            out[i] = value
    return out


def highest(values: Sequence[float], length: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    for i in range(length - 1, len(values)):
        out[i] = max(float(v) for v in values[i - length + 1 : i + 1])
    return out


def lowest(values: Sequence[float], length: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    for i in range(length - 1, len(values)):
        out[i] = min(float(v) for v in values[i - length + 1 : i + 1])
    return out


def highestbars(values: Sequence[float], length: int) -> list[int | None]:
    """Offset to the highest bar in the window: 0 = current, negative = older."""

    out: list[int | None] = [None] * len(values)
    for i in range(length - 1, len(values)):
        window = values[i - length + 1 : i + 1]
        best = max(range(len(window)), key=lambda j: (float(window[j]), j))
        out[i] = best - (len(window) - 1)
    return out


def lowestbars(values: Sequence[float], length: int) -> list[int | None]:
    out: list[int | None] = [None] * len(values)
    for i in range(length - 1, len(values)):
        window = values[i - length + 1 : i + 1]
        best = min(range(len(window)), key=lambda j: (float(window[j]), -j))
        out[i] = best - (len(window) - 1)
    return out


def shift(values: Sequence[float | None], bars: int = 1) -> list[float | None]:
    if bars <= 0:
        return list(values)
    return [None] * bars + list(values[:-bars])


def diff(values: Sequence[float], bars: int = 1) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    for i in range(bars, len(values)):
        out[i] = float(values[i]) - float(values[i - bars])
    return out


def max_abs(values: Sequence[float | None]) -> list[float | None]:
    return [None if v is None else abs(float(v)) for v in values]


def as_float_list(values: Iterable[float]) -> list[float]:
    return [float(v) for v in values]
