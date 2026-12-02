"""Spin-filler suggestions for the trim strip, found off the GUI thread (#241).

`SuggestionService.request(keys)` measures each line's raw record on the
`Refiner` worker (the runner the slices dock and the cut sections use: one
ordered list at a time, results landed on the GUI thread). A job captures only
what it needs when it is made on the GUI thread (the line, which is frozen) and
touches no Qt object. The service never writes to the site: it keeps a cache and
`suggestions(key)` filters it by the line's own trims and kept rows.

The cache key is the file's `(path, size, mtime_ns)`, so a replaced file is
measured again and an unchanged one never is, however often it is asked for.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from nsgeo.geometry import TrackPlacement, squeezed
from nsgeo.io import DzxError, read_dzx
from nsgeo.model import Line, mostly_covered, raw_record
from nsgeo.suggest import Suggestion, find_repeats, skip_rows_for
from qgis.PyQt.QtCore import QObject, pyqtSignal

from nsgeo_qgis.log import log
from nsgeo_qgis.refine import Refiner

FileSignature = tuple[str, int, int]


def file_signature(line: Line) -> FileSignature | None:
    """`(path, size, mtime_ns)` of the line's file, or None if it cannot be read."""
    try:
        st = line.path.stat()
    except OSError:
        return None
    return (str(line.path), st.st_size, st.st_mtime_ns)


class SuggestionJob:
    """Measure one line. `run` is on the worker; `result` is read on landing."""

    def __init__(self, key: str, line: Line, signature: FileSignature) -> None:
        self.key = key
        self.signature = signature
        self._line = line
        self.result: list[Suggestion] = []

    def run(self, should_stop: Callable[[], bool]) -> None:
        line = self._line
        data = raw_record(line)
        try:
            info = read_dzx(line.path)
        except DzxError:
            info = None  # a sidecar that will not parse is no marks, not no suggestions
        marks = [m.scan for m in info.marks] if info is not None else []
        squeezes = []
        if isinstance(line.placement, TrackPlacement):
            squeezes = squeezed(line.distance_along())
        if should_stop():
            return
        self.result = find_repeats(
            data, skip_rows=skip_rows_for(data), marks=marks, squeezed=squeezes
        )


class SuggestionService(QObject):
    ready = pyqtSignal(str)  # a line's suggestions are computed; carries its key

    def __init__(self, session, parent: QObject | None = None) -> None:
        super().__init__(parent or session)
        self._session = session
        self._cache: dict[FileSignature, list[Suggestion]] = {}
        self._wanted: dict[str, FileSignature] = {}
        self._refiner = Refiner(self, thread_name_prefix="nsgeo-suggest")

    def request(self, keys: Sequence[str]) -> None:
        """Measure the lines under `keys` in the background. A line already
        measured (same file) is answered at once with `ready`; the rest run in
        order, together with any still pending from an earlier request."""
        for key in dict.fromkeys(keys):
            try:
                line = self._session.line_for_key(key)
            except KeyError:
                continue
            sig = file_signature(line)
            if sig is None:
                continue
            if sig in self._cache:
                self.ready.emit(key)
            else:
                self._wanted[key] = sig
        self._start()

    def _start(self) -> None:
        jobs = []
        for key, sig in list(self._wanted.items()):
            try:
                line = self._session.line_for_key(key)
            except KeyError:
                del self._wanted[key]
                continue
            if sig not in self._cache:
                jobs.append(SuggestionJob(key, line, sig))
        if jobs:
            # Starting a list cancels the one running, so the pending lines ride along.
            self._refiner.start(jobs, self._landed, self._failed)

    def settle(self, timeout_s: float) -> bool:
        """Wait up to `timeout_s` for the running measure to land (see `Refiner.settle`)."""
        return self._refiner.settle(timeout_s)

    def _landed(self, job: SuggestionJob) -> None:
        self._cache[job.signature] = job.result
        for key in [k for k, sig in self._wanted.items() if sig == job.signature]:
            del self._wanted[key]
            self.ready.emit(key)

    def _failed(self, message: str) -> None:
        log(f"trim suggestions failed: {message}")
        self._wanted.clear()

    def suggestions(self, key: str) -> list[Suggestion] | None:
        """The line's suggestions, or None when not computed yet. Ranges already
        trimmed, and ranges mostly covered by a kept row, are left out."""
        try:
            line = self._session.line_for_key(key)
        except KeyError:
            return None
        sig = file_signature(line)
        found = self._cache.get(sig) if sig is not None else None
        if found is None:
            return None
        trimmed = line.trimmed_traces()
        return [
            s
            for s in found
            if not all(i in trimmed for i in range(s.first, s.last + 1))
            and not mostly_covered(s.first, s.last, line.kept)
        ]

    def close(self) -> None:
        self._refiner.shutdown()
