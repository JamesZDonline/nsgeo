"""Where a velocity came from: a record of the fits that made it.

A line's or a grid's velocity can be set from one saved hyperbola fit or from
the plain mean of several. The record copies each member's numbers as they
were used, so it stays reproducible after a member fit is deleted, its line
is removed or moved, or its line's time zero changes (grid velocity spec §7).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from nsgeo.velocity_fit import StoredFit
from nsgeo.velocity_spread import fit_spread

__all__ = [
    "METHOD_FIT",
    "METHOD_MEAN",
    "METHOD_WEIGHTED_MEAN",
    "SourceFit",
    "VelocitySource",
]

METHOD_FIT = "fit"
METHOD_MEAN = "mean"
METHOD_WEIGHTED_MEAN = "weighted mean"  # read from old files, never written
_METHODS = (METHOD_FIT, METHOD_MEAN, METHOD_WEIGHTED_MEAN)


@dataclass(frozen=True)
class SourceFit:
    """One member of a record: a fit's identity and its numbers as used."""

    line_key: str
    fit_id: str
    fitted_at: str
    line_label: str
    t0_ns: float
    v_m_ns: float
    v_stderr_m_ns: float
    zero_ns: float
    # The antenna separation and lead the numbers were measured with
    # (`StoredFit`); saved only when not 0.
    antsep_m: float = 0.0
    lead_ns: float = 0.0

    @classmethod
    def of(cls, line_key: str, fit_id: str, line_label: str, fit: StoredFit) -> SourceFit:
        """Copy `fit`'s numbers. The caller passes the fit already measured at
        the zero it used."""
        return cls(
            line_key=line_key,
            fit_id=fit_id,
            fitted_at=fit.fitted_at,
            line_label=line_label,
            t0_ns=fit.t0_ns,
            v_m_ns=fit.v_m_ns,
            v_stderr_m_ns=fit.v_stderr_m_ns,
            zero_ns=fit.zero_ns,
            antsep_m=fit.antsep_m,
            lead_ns=fit.lead_ns,
        )

    def names(self, fit_id: str, fit: StoredFit) -> bool:
        """True when `fit` is the fit this member copied: same id and `fitted_at`."""
        return self.fit_id == fit_id and self.fitted_at == fit.fitted_at

    def to_dict(self) -> dict[str, Any]:
        doc: dict[str, Any] = {
            "line_key": self.line_key,
            "fit_id": self.fit_id,
            "fitted_at": self.fitted_at,
            "line_label": self.line_label,
            "t0_ns": self.t0_ns,
            "v_m_ns": self.v_m_ns,
            "v_stderr_m_ns": self.v_stderr_m_ns,
            "zero_ns": self.zero_ns,
        }
        if self.antsep_m:
            doc["antsep_m"] = self.antsep_m
        if self.lead_ns:
            doc["lead_ns"] = self.lead_ns
        return doc

    @classmethod
    def from_dict(cls, doc: dict[str, Any]) -> SourceFit:
        return cls(
            line_key=_text(doc["line_key"]),
            fit_id=_text(doc["fit_id"]),
            fitted_at=_text(doc["fitted_at"]),
            line_label=_text(doc["line_label"]),
            t0_ns=_finite_number(doc["t0_ns"]),
            v_m_ns=_finite_number(doc["v_m_ns"]),
            v_stderr_m_ns=_finite_number(doc["v_stderr_m_ns"]),
            zero_ns=_finite_number(doc["zero_ns"]),
            antsep_m=_finite_number(doc.get("antsep_m", 0.0)),
            lead_ns=_finite_number(doc.get("lead_ns", 0.0)),
        )


def _finite_number(value: object) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"expected a number, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"expected a finite number, got {value!r}")
    return number


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError(f"expected text, got {value!r}")
    return value


@dataclass(frozen=True)
class VelocitySource:
    """The record behind a velocity: `method` is `fit` (exactly one member,
    whose numbers are the velocity), `mean` (several members, their plain mean
    and its standard error) or `weighted mean` (an older file's inverse-variance
    mean, still read, never written). `applied_at` is when it was applied, None
    for a record migrated from an older file."""

    method: str
    members: tuple[SourceFit, ...]
    v_m_ns: float
    v_stderr_m_ns: float
    applied_at: str | None

    @classmethod
    def from_fits(cls, members: Sequence[SourceFit], applied_at: str | None) -> VelocitySource:
        if not members:
            raise ValueError("no fits")
        if len(members) == 1:
            m = members[0]
            return cls(METHOD_FIT, (m,), m.v_m_ns, m.v_stderr_m_ns, applied_at)
        spread = fit_spread([m.v_m_ns for m in members])
        assert spread.se is not None  # two or more members
        return cls(METHOD_MEAN, tuple(members), spread.mean, spread.se, applied_at)

    @property
    def is_average(self) -> bool:
        """True for a record of several fits, new or old."""
        return self.method in (METHOD_MEAN, METHOD_WEIGHTED_MEAN)

    def summary(self) -> str:
        if self.method == METHOD_FIT:
            return f"fit on {self.members[0].line_label}"
        return f"average of {len(self.members)} fits"

    def to_dict(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "members": [m.to_dict() for m in self.members],
            "v_m_ns": self.v_m_ns,
            "v_stderr_m_ns": self.v_stderr_m_ns,
            "applied_at": self.applied_at,
        }

    @classmethod
    def from_dict(cls, doc: dict[str, Any]) -> VelocitySource:
        """Raises ValueError for an unknown method, no members, a `fit` with
        more than one member or a bad number."""
        try:
            method = doc["method"]
            if method not in _METHODS:
                raise ValueError(f"unknown method {method!r}")
            raw = doc["members"]
            if not isinstance(raw, list) or not raw:
                raise ValueError("a velocity source needs at least one member")
            if method == METHOD_FIT and len(raw) != 1:
                raise ValueError(f"a {METHOD_FIT!r} record has exactly one member, not {len(raw)}")
            applied_at = doc.get("applied_at")
            if applied_at is not None:
                applied_at = _text(applied_at)
            return cls(
                method=method,
                members=tuple(SourceFit.from_dict(m) for m in raw),
                v_m_ns=_finite_number(doc["v_m_ns"]),
                v_stderr_m_ns=_finite_number(doc["v_stderr_m_ns"]),
                applied_at=applied_at,
            )
        except (KeyError, TypeError) as exc:
            raise ValueError(f"malformed velocity source: {exc!r}") from exc
