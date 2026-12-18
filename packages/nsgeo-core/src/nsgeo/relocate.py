"""Finding a site's data files after they have moved (#317).

A site saved with files outside its folder records them by absolute path, so
copying them off an external drive, or mounting a share somewhere else, leaves
the site unable to open. `Relocator` works out where they went: point it at
the new place of one missing file and it infers how the folder moved and looks
for the rest there; or have it search a folder by file name. Every candidate
is checked to be the same file before it is used. What it finds is handed to
`load_site(path, relocated=relocator.found)`.

Nothing here writes anything: not the survey file, not the data files.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import Any

from nsgeo.io import RadarFileError, format_for, read_header, trace_count
from nsgeo.mag import MagFile, MagSetup
from nsgeo.project import (
    MissingFile,
    _expected,
    _file_entries,
    _label,
    _missing_files,
    _read_doc,
)

__all__ = [
    "Outcome",
    "Relocator",
    "folder_move",
    "relocation_problem",
]


def folder_move(old: PurePath, new: Path) -> tuple[PurePath, Path] | None:
    """How a folder moved, from one file's old and new paths, or None.

    The longest run of trailing parts the two paths share (the file name at
    least) is taken as unchanged; what comes before it on each side is the old
    folder and the new one. `/media/drive/Survey/GRID1/L0.DZT` found at
    `/data/Survey/GRID1/L0.DZT` gives (`/media/drive`, `/data`). None when the
    file names differ: a renamed file says nothing about its folder. The shared
    run never takes a whole path, so each folder is at least its root."""
    if old.name != new.name:
        return None
    a, b = old.parts, new.parts
    shared = 0
    limit = min(len(a), len(b)) - 1
    while shared < limit and a[-1 - shared] == b[-1 - shared]:
        shared += 1
    return PurePath(*a[: len(a) - shared]), Path(*b[: len(b) - shared])


def _shared_tail(a: PurePath, b: PurePath) -> int:
    """How many trailing parts `a` and `b` share."""
    n = 0
    for x, y in zip(reversed(a.parts), reversed(b.parts)):
        if x != y:
            break
        n += 1
    return n


def _same_file(path: Path) -> str:
    """A spelling two paths to one file share: resolved, in the platform's case."""
    return os.path.normcase(str(Path(path).resolve()))


def _trace_refs(entry: dict[str, Any]) -> int:
    """The highest 0-based trace a line entry refers to, or -1 for none:
    its trims, kept rows, real carries, GPS fixes and velocity fits."""
    refs: list[int] = []

    def take(value: Any) -> None:
        if isinstance(value, int) and not isinstance(value, bool):
            refs.append(value)

    for name in ("trims", "kept"):
        for row in entry.get(name) or []:
            if isinstance(row, dict):
                take(row.get("last"))
    for pair in entry.get("real_carries") or []:
        if isinstance(pair, list):
            for value in pair:
                take(value)
    placement = entry.get("placement")
    if isinstance(placement, dict):
        for row in placement.get("fixes") or []:
            if isinstance(row, list) and row:
                take(row[0])
    fits = entry.get("velocity_fits")
    for fit in fits.values() if isinstance(fits, dict) else []:
        if isinstance(fit, dict):
            take(fit.get("apex_trace"))
            for point in fit.get("points") or []:
                if isinstance(point, list) and point:
                    take(point[0])
    return max(refs, default=-1)


def _line_problem(missing: MissingFile, entry: dict[str, Any], candidate: Path) -> str | None:
    try:
        want = format_for(missing.expected)
    except RadarFileError:
        want = None
    try:
        got = format_for(candidate)
    except RadarFileError:
        return "is not a radar file nsgeo reads"
    if want is not None and got.name != want.name:
        return f"is a {got.name} file, but the site's line is a {want.name} file"
    try:
        header = read_header(candidate)
        n_traces = trace_count(candidate, header)
    except (RadarFileError, OSError, ValueError) as exc:
        return f"cannot be read: {exc}"
    want_traces, want_samples = entry.get("n_traces"), entry.get("n_samples")
    if _count(want_traces) and _count(want_samples):
        if (n_traces, header.n_samples) != (want_traces, want_samples):
            return (
                f"has {n_traces} traces of {header.n_samples} samples, "
                f"but the site's line had {want_traces} of {want_samples}"
            )
        return None
    # A site last saved before the counts: only the traces it names can be checked.
    last = _trace_refs(entry)
    if last >= n_traces:
        return f"has {n_traces} traces, but the site refers to trace {last + 1}"
    return None


def _count(value: Any) -> bool:
    """A saved count: a whole number, not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _mag_problem(entry: dict[str, Any], candidate: Path) -> str | None:
    try:
        setup = MagSetup.from_dict(entry.get("setup", {}))
    except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
        setup = MagSetup()
    try:
        mag = MagFile.open(candidate, "", setup)
    except (OSError, ValueError) as exc:
        return f"is not a Grad601 grid file: {exc}"
    want = (entry.get("n_traverses"), entry.get("n_readings"))
    if all(isinstance(n, int) and not isinstance(n, bool) for n in want):
        if (mag.n_rows, mag.n_readings) != want:
            return (
                f"has {mag.n_rows} traverses of {mag.n_readings} readings, "
                f"but the site's file had {want[0]} of {want[1]}"
            )
        return None
    # A site saved before the counts were: only the traverses its corrections name.
    corrections = entry.get("corrections")
    rows = []
    for key in corrections if isinstance(corrections, dict) else []:
        try:
            rows.append(int(key))
        except (TypeError, ValueError):
            continue
    last = max(rows, default=-1)
    if last >= mag.n_rows:
        return f"has {mag.n_rows} traverses, but the site corrects traverse {last + 1}"
    return None


def relocation_problem(missing: MissingFile, entry: dict[str, Any], candidate: Path) -> str | None:
    """Why `candidate` is not the file `missing` names, or None when it may be.

    `entry` is the file's entry in the survey file. A radar line must be of
    the same format, readable (so the files read beside it, such as a DT1's
    .HD, must be beside it too), and have the trace and sample counts the
    site saved. A mag file must read as a Grad601 file with the traverse and
    reading counts the site saved. A site saved before it saved counts asks
    only for every trace it refers to (trims, kept rows, carries, GPS fixes,
    fits) and every traverse its corrections name. The reason reads after
    the file's name: "L0.DZT has 40 traces of 512 samples, but ..."."""
    if not candidate.is_file():
        return "is not a file"
    if missing.kind == "mag":
        return _mag_problem(entry, candidate)
    return _line_problem(missing, entry, candidate)


@dataclass
class Outcome:
    """What one `Relocator.point` or `Relocator.search` did.

    `found`: the stored paths it found a same-data file for, in the order of
    the missing files. `refused`: stored path -> why the file it found there
    is not the same. `ambiguous`: stored path -> every same-data file by that
    name, when a search found more than one; the caller asks which, and
    passes the answer to `Relocator.choose`."""

    found: list[str] = field(default_factory=list)
    refused: dict[str, str] = field(default_factory=dict)
    ambiguous: dict[str, list[Path]] = field(default_factory=dict)


class Relocator:
    """Finds a site's missing files in their new places, never writing anything.

    `missing` is every file the survey file refers to that is not where it
    says, fixed when the relocator is made. `found` maps a stored path to the
    file chosen for it, `refused` to why the last file tried for it was not
    the same. Pass `found` to `load_site(..., relocated=...)` once
    `still_missing` is empty."""

    def __init__(self, json_path: str | Path) -> None:
        self.json_path = Path(json_path)
        doc = _read_doc(self.json_path)
        root = self.json_path.parent.resolve()
        self.missing: tuple[MissingFile, ...] = tuple(_missing_files(doc, root))
        entries: dict[str, dict[str, Any]] = {}
        for field_name in ("lines", "mag_files"):
            for entry in doc.get(field_name) or []:
                if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                    entries.setdefault(entry["path"], entry)
        self._entries = entries
        self._by_stored = {m.stored: m for m in self.missing}
        # The files the site already uses where they are: never a candidate.
        self._present = {
            _same_file(_expected(entry["path"], root)): _label(kind, entry)
            for kind, entry in _file_entries(doc)
            if entry["path"] not in self._by_stored
        }
        self.found: dict[str, Path] = {}
        self.refused: dict[str, str] = {}

    @property
    def still_missing(self) -> list[MissingFile]:
        return [m for m in self.missing if m.stored not in self.found]

    def groups(self) -> list[tuple[PurePath, list[MissingFile]]]:
        """Every missing file, found or not, by the folder it was in, in
        first-seen order."""
        out: dict[PurePath, list[MissingFile]] = {}
        for m in self.missing:
            out.setdefault(m.expected.parent, []).append(m)
        return list(out.items())

    def problem(self, stored: str, candidate: Path) -> str | None:
        """Why `candidate` is not the file stored as `stored`, or None: it is
        already used for another file of the site, or it is not the same file."""
        used = self._used_by(stored, candidate)
        if used is not None:
            return f"is already used for {used}"
        return relocation_problem(self._by_stored[stored], self._entries[stored], candidate)

    def _used_by(self, stored: str, candidate: Path) -> str | None:
        """The label of the other file `candidate` already stands for, or None."""
        same = _same_file(candidate)
        for other, path in self.found.items():
            if other != stored and _same_file(path) == same:
                return self._by_stored[other].label
        return self._present.get(same)

    def choose(self, stored: str, candidate: str | Path) -> str | None:
        """Use `candidate` for the one file stored as `stored`, if it is the
        same file. Returns why not, or None when it was taken."""
        candidate = Path(candidate)
        reason = self.problem(stored, candidate)
        if reason is not None:
            self.refused[stored] = reason
            self.found.pop(stored, None)
            return reason
        self.found[stored] = candidate
        self.refused.pop(stored, None)
        return None

    def point(self, stored: str, candidate: str | Path) -> Outcome:
        """The user's pick for one file: take it, work out how its folder
        moved, and look for every other still-missing file under the old
        folder in the same place in the new one."""
        candidate = Path(candidate)
        outcome = Outcome()
        reason = self.choose(stored, candidate)
        if reason is not None:
            outcome.refused[stored] = reason
            return outcome
        took = {stored}
        move = folder_move(self._by_stored[stored].expected, candidate)
        if move is not None:
            old_folder, new_folder = move
            for m in self.still_missing:
                try:
                    there = new_folder / m.expected.relative_to(old_folder)
                except ValueError:
                    continue
                if not there.exists():
                    continue
                reason = self.choose(m.stored, there)
                if reason is None:
                    took.add(m.stored)
                else:
                    outcome.refused[m.stored] = reason
        outcome.found = [m.stored for m in self.missing if m.stored in took]
        return outcome

    def search(self, folder: str | Path) -> Outcome:
        """Look for every still-missing file under `folder`, by its exact file
        name. Folders whose names start with a dot are skipped."""
        names = {m.expected.name for m in self.still_missing}
        seen: dict[str, list[Path]] = {}
        for here, dirs, files in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in files:
                if name in names:
                    seen.setdefault(name, []).append(Path(here) / name)
        outcome = Outcome()
        sharing: dict[str, list[MissingFile]] = {}
        for m in self.still_missing:
            sharing.setdefault(m.expected.name, []).append(m)
        for name, group in sharing.items():
            candidates = seen.get(name, [])
            if candidates:
                self._match(group, candidates, outcome)
        order = {m.stored: i for i, m in enumerate(self.missing)}
        outcome.found.sort(key=order.__getitem__)
        return outcome

    def _match(self, group: list[MissingFile], candidates: list[Path], outcome: Outcome) -> None:
        """Assign `candidates`, every file found by one name, to the missing
        files of that name in `group`.

        One missing file: the one same-data candidate is taken, several are
        asked about. Several missing files sharing the name (GSSI writes
        `FILE____001.DZT` in every project folder): each takes the candidate
        whose folders match its old ones best, when that candidate is the only
        best and shares at least its parent folder's name, and no other file
        of the name wants it; the rest are asked about. A file is never given
        to two."""
        options: dict[str, list[Path]] = {}
        for m in group:
            reasons = {c: self.problem(m.stored, c) for c in candidates}
            same = [c for c, why in reasons.items() if why is None]
            if same:
                options[m.stored] = same
            else:
                reason = str(next(iter(reasons.values())))
                self.refused[m.stored] = reason
                outcome.refused[m.stored] = reason
        wants: dict[str, Path] = {}
        for m in group:
            same = options.get(m.stored, [])
            if len(group) == 1:
                if len(same) == 1:
                    wants[m.stored] = same[0]
                continue
            tails = {c: _shared_tail(m.expected, c) for c in same}
            best = max(tails.values(), default=0)
            tops = [c for c, n in tails.items() if n == best]
            if best >= 2 and len(tops) == 1:
                wants[m.stored] = tops[0]
        claimed = [_same_file(c) for c in wants.values()]
        for stored, candidate in wants.items():
            if claimed.count(_same_file(candidate)) == 1 and self.choose(stored, candidate) is None:
                outcome.found.append(stored)
        for m in group:
            if m.stored in self.found:
                continue
            left = [c for c in options.get(m.stored, []) if self.problem(m.stored, c) is None]
            if left:
                outcome.ambiguous[m.stored] = left
