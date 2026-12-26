"""The numbers a formula is worked on: written decimals kept exact, rounded half up.

A float cannot hold 1.005 or 0.335, so a product that is half a cent on paper lands a hair under it and loses the cent.
``Exact`` is a float that also carries the figure it stands for as a fraction. Sums, products and quotients of it are
worked on the fractions; ``round`` and a format such as ``:.2f`` go half up on the exact figure, so the printed working
and the figure given are the same. A formula runs on it unchanged: see ``worked_exactly``.
"""
from __future__ import annotations

import operator
import re
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache
from types import FunctionType
from typing import Any, Callable, Optional

_FIXED = re.compile(r"(?P<head>.*)\.(?P<places>\d+)(?P<kind>[f%])", re.DOTALL)


def _fraction(value: Any) -> Optional[Fraction]:
    """The figure a number writes: a float is the shortest decimal that reads back as it."""
    if isinstance(value, Exact):
        return value.exact
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, float) and value - value == 0:  # neither infinite nor "not a number"
        return Fraction(repr(float(value)))
    return None


def _half_up(value: Fraction, places: int) -> int:
    """How many units of the last place, a half going away from zero."""
    scale = Fraction(10) ** places
    whole = (abs(value) * scale * 2 + 1) // 2
    return -int(whole) if value < 0 else int(whole)


def _worked(work: Callable, plain: Callable, turned: bool = False) -> Callable:
    def op(self: "Exact", other: Any) -> Any:
        theirs = _fraction(other)
        if theirs is None:
            return plain(self, other)
        return Exact.of(work(theirs, self.exact) if turned else work(self.exact, theirs))
    return op


def _held(test: Callable, plain: Callable) -> Callable:
    def op(self: "Exact", other: Any) -> Any:
        theirs = _fraction(other)
        return plain(self, other) if theirs is None else test(self.exact, theirs)
    return op


class Exact(float):
    """A float with the exact figure behind it. ``whole`` only keeps "10" printed as "10" when it was given so."""

    exact: Fraction
    whole: bool

    def __new__(cls, value: Any = 0.0) -> Any:
        number = float(value)
        figure = _fraction(value if isinstance(value, (int, float)) else number)
        if figure is None:
            return number
        self = super().__new__(cls, number)
        self.exact, self.whole = figure, False
        return self

    @classmethod
    def of(cls, figure: Fraction) -> "Exact":
        self = super().__new__(cls, figure)  # OverflowError when no float is that large
        self.exact, self.whole = figure, False
        return self

    @classmethod
    def given(cls, value: Any) -> Any:
        """An input as the formula receives it."""
        self = cls(value)
        if isinstance(self, cls):
            self.whole = isinstance(value, int)
        return self

    __add__ = _worked(operator.add, float.__add__)
    __radd__ = _worked(operator.add, float.__radd__, turned=True)
    __sub__ = _worked(operator.sub, float.__sub__)
    __rsub__ = _worked(operator.sub, float.__rsub__, turned=True)
    __mul__ = _worked(operator.mul, float.__mul__)
    __rmul__ = _worked(operator.mul, float.__rmul__, turned=True)
    __truediv__ = _worked(operator.truediv, float.__truediv__)
    __rtruediv__ = _worked(operator.truediv, float.__rtruediv__, turned=True)
    __eq__ = _held(operator.eq, float.__eq__)
    __ne__ = _held(operator.ne, float.__ne__)
    __lt__ = _held(operator.lt, float.__lt__)
    __le__ = _held(operator.le, float.__le__)
    __gt__ = _held(operator.gt, float.__gt__)
    __ge__ = _held(operator.ge, float.__ge__)
    __hash__ = float.__hash__

    def __pow__(self, power: Any, modulo: Any = None) -> Any:
        if isinstance(power, int) and modulo is None:
            return Exact.of(self.exact ** power)
        return float.__pow__(self, power)

    def __neg__(self) -> "Exact":
        return Exact.of(-self.exact)

    def __pos__(self) -> "Exact":
        return self

    def __abs__(self) -> "Exact":
        return Exact.of(abs(self.exact))

    def __round__(self, places: Optional[int] = None) -> Any:
        if places is None:
            return _half_up(self.exact, 0)
        return Exact.of(Fraction(_half_up(self.exact, places)) / Fraction(10) ** places)

    def __format__(self, spec: str) -> str:
        fixed = _FIXED.fullmatch(spec)
        if fixed is None:
            return format(int(self.exact) if self.whole and not spec else float(self), spec)
        places, percent = int(fixed["places"]), fixed["kind"] == "%"
        units = _half_up(self.exact, places + 2 * percent)
        shown = Decimal((int(units < 0), tuple(int(d) for d in str(abs(units))), -places))
        return format(shown, f"{fixed['head']}.{places}f") + "%" * percent

    def __repr__(self) -> str:
        return str(int(self.exact)) if self.whole else float.__repr__(self)

    __str__ = __repr__


@lru_cache(maxsize=None)
def worked_exactly(fn: Callable) -> Callable:
    """The same formula, line for line, with ``Exact`` where its own code says ``float``: ``float(rate)`` in its body
    then keeps the written figure instead of dropping it for the nearest binary one."""
    run = FunctionType(fn.__code__, {**fn.__globals__, "float": Exact}, fn.__name__, fn.__defaults__, fn.__closure__)
    run.__kwdefaults__ = fn.__kwdefaults__
    return run


def as_plain(value: Any) -> Any:
    """A result with ordinary numbers in it, for whoever reads it."""
    if isinstance(value, Exact):
        return int(value.exact) if value.whole else float(value)
    if isinstance(value, dict):
        return {key: as_plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [as_plain(item) for item in value]
    return value


# ---- Product helpers built on the same conventions ------------------------------------------------
from decimal import InvalidOperation, ROUND_HALF_UP

PI = Decimal("3.14159265358979323846264338327950288419716939937510")


def decimal(value: Any, field: str = "value") -> Decimal:
    """A written number kept exact; floats are read as their shortest decimal."""
    from ..errors import unprocessable
    if isinstance(value, bool) or value is None:
        raise unprocessable(f"{field} takes a number", field)
    if isinstance(value, Decimal):
        d = value
    elif isinstance(value, int):
        d = Decimal(value)
    elif isinstance(value, float):
        d = Decimal(repr(value))
    elif isinstance(value, str) and value.strip():
        try:
            d = Decimal(value.strip())
        except InvalidOperation:
            raise unprocessable(f"{field} takes a number, not {value!r}", field)
    else:
        raise unprocessable(f"{field} takes a number", field)
    if not d.is_finite():
        raise unprocessable(f"{field} takes a finite number", field)
    return d


def q(value: Any, places: int) -> Decimal:
    """Round half up on the exact decimal figure, for display only."""
    d = value if isinstance(value, Decimal) else decimal(value)
    quantum = Decimal(1).scaleb(-places)
    return d.quantize(quantum, rounding=ROUND_HALF_UP)


def num(value: Any, places: int | None = None) -> Any:
    """JSON number for a reply: exact integer when whole, else float; optionally display-rounded."""
    d = value if isinstance(value, Decimal) else decimal(value)
    if places is not None:
        d = q(d, places)
    if d == d.to_integral_value():
        return int(d)
    return float(d)


def shown(value: Any, places: int) -> str:
    return format(q(value, places), f".{places}f")


def pct(value: Decimal, places: int = 1) -> str:
    return f"{q(value * 100, places):.{places}f}%"
