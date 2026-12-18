"""Find moved data files (#317): the dialog Open site... shows when a site's
files are not where it was saved with them.

A thin view over `nsgeo.relocate.Relocator`, which holds every rule (how a
folder moved, the folder search, the same-file check) and is tested on plain
paths without QGIS. The dialog lists the missing files by the folder they were
in; **Locate…** asks where the selected one is now, **Search a folder…** looks
for every file still missing by name, and **Open** is on only once every file
is found. Nothing here writes anything: the plugin opens the site with
`found()` and marks it unsaved, and only a save records the new paths.

Modeless, like every dialog in this plugin: `show()` plus `finished`, never
`exec()`. See `plugin.py`'s module docstring for why.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from nsgeo.relocate import Outcome, Relocator
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from nsgeo_qgis.log import log as _log
from nsgeo_qgis.ui.busy import busy_cursor

HEADERS = ("File", "Kind", "Now")
KINDS = {"line": "GPR line", "mag": "Mag file"}
STORED = Qt.ItemDataRole.UserRole


def _files(n: int) -> str:
    return "1 file" if n == 1 else f"{n} files"


class RelocateDialog(QDialog):
    def __init__(self, relocator: Relocator, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Find moved data files")
        self.setModal(False)
        self.relocator = relocator
        n = len(relocator.missing)
        layout = QVBoxLayout(self)
        self.intro = QLabel(
            f"{_files(n)} this site uses {'is' if n == 1 else 'are'} not where "
            f"{'it was' if n == 1 else 'they were'} when it was saved. Point at where "
            "any one of them is now, and nsgeo looks for the rest of its folder in the "
            "same place."
        )
        self.intro.setWordWrap(True)
        layout.addWidget(self.intro)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(len(HEADERS))
        self.tree.setHeaderLabels(list(HEADERS))
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setMinimumWidth(640)
        layout.addWidget(self.tree)
        self._items: dict[str, QTreeWidgetItem] = {}
        self._order = {m.stored: i for i, m in enumerate(relocator.missing)}
        self._groups: list[tuple[QTreeWidgetItem, list[str]]] = []
        for folder, files in relocator.groups():
            group = QTreeWidgetItem([str(folder), "", ""])
            self.tree.addTopLevelItem(group)
            for m in files:
                item = QTreeWidgetItem([m.expected.name, KINDS.get(m.kind, m.kind), ""])
                item.setData(0, STORED, m.stored)
                item.setToolTip(0, f"{m.label}: was {m.expected}")
                group.addChild(item)
                self._items[m.stored] = item
            self._groups.append((group, [m.stored for m in files]))
            group.setExpanded(True)
        self.tree.resizeColumnToContents(0)
        self.tree.currentItemChanged.connect(self._on_current_changed)

        buttons = QHBoxLayout()
        self.locate_button = QPushButton("Locate…")
        self.locate_button.setToolTip("Point at where the selected file is now")
        self.locate_button.clicked.connect(self._on_locate)
        self.search_button = QPushButton("Search a folder…")
        self.search_button.setToolTip("Look for every file still missing, by name, in a folder")
        self.search_button.clicked.connect(self._on_search)
        buttons.addWidget(self.locate_button)
        buttons.addWidget(self.search_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        box = QDialogButtonBox()
        self.open_button = box.addButton("Open", QDialogButtonBox.ButtonRole.AcceptRole)
        box.addButton(QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)
        self._refresh()
        self.status.setText(self._summary())
        self._on_current_changed()

    # ---- what the plugin reads ------------------------------------------------
    def found(self) -> dict[str, Path]:
        """Stored path -> where it is now, for `SiteSession.open_site`."""
        return dict(self.relocator.found)

    # ---- actions (the buttons call these after asking) -------------------------
    def locate(self, stored: str, path: str | Path) -> None:
        """The user's answer for one file: take it and look for the rest of
        its folder in the same place."""
        self._report(self.relocator.point(stored, path))

    def search_folder(self, folder: str | Path) -> None:
        """Look for every file still missing under `folder`, asking which one
        when a name is found in more than one place."""
        with busy_cursor():
            self.status.setText("Searching…")
            QApplication.processEvents()
            outcome = self.relocator.search(folder)
        for stored, candidates in outcome.ambiguous.items():
            # An earlier answer may have taken one of these files.
            left = [c for c in candidates if self.relocator.problem(stored, c) is None]
            if not left:
                continue
            name = self._items[stored].text(0)
            label = self.relocator.missing[self._order[stored]].label
            question = (
                f"{name} is in more than one place. Which is the site's?"
                if len(left) > 1
                else f"Several of the site's files are named {name}. Is this one {label}'s?"
            )
            choice, ok = QInputDialog.getItem(
                self, "Which file?", question, [str(c) for c in left], 0, False
            )
            if ok and choice:
                reason = self.relocator.choose(stored, Path(choice))
                if reason is None:
                    outcome.found.append(stored)
                else:
                    outcome.refused[stored] = reason
        self._report(outcome, searched=True)

    # ---- slots ---------------------------------------------------------------
    def _selected(self) -> str | None:
        item = self.tree.currentItem()
        stored = item.data(0, STORED) if item is not None else None
        return stored if isinstance(stored, str) else None

    def _on_current_changed(self, *_args: Any) -> None:
        self.locate_button.setEnabled(self._selected() is not None)

    def _on_locate(self) -> None:
        try:
            stored = self._selected()
            if stored is None:
                return
            item = self._items[stored]
            start = str(self.relocator.found.get(stored, Path.home()))
            path, _ = QFileDialog.getOpenFileName(
                self, f"Where is {item.text(0)} now?", start, "All files (*)"
            )
            if path:
                self.locate(stored, path)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise; the status line reports
            _log(f"could not locate the file: {exc}")
            self.status.setText(f"could not locate the file: {exc}")

    def _on_search(self) -> None:
        try:
            folder = QFileDialog.getExistingDirectory(self, "Search a folder", str(Path.home()))
            if folder:
                self.search_folder(folder)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise; the status line reports
            _log(f"could not search the folder: {exc}")
            self.status.setText(f"could not search the folder: {exc}")

    # ---- the view ------------------------------------------------------------
    def _refresh(self) -> None:
        r = self.relocator
        for stored, item in self._items.items():
            if stored in r.found:
                item.setText(2, str(r.found[stored]))
                item.setToolTip(2, str(r.found[stored]))
            elif stored in r.refused:
                item.setText(2, f"not used: {r.refused[stored]}")
                item.setToolTip(2, r.refused[stored])
            else:
                item.setText(2, "missing")
                item.setToolTip(2, "")
        for group, members in self._groups:
            left = sum(1 for s in members if s not in r.found)
            group.setText(2, f"{left} of {len(members)} missing" if left else "all found")
        self.open_button.setEnabled(not r.still_missing)

    def _summary(self) -> str:
        left = len(self.relocator.still_missing)
        if not left:
            return "Every file is found. Open the site, then save it to record where they are."
        return f"{_files(left)} {'is' if left == 1 else 'are'} still missing."

    def _report(self, outcome: Outcome, searched: bool = False) -> None:
        self._refresh()
        parts = [
            f"{self._items[stored].text(0)} was not used: {reason}."
            for stored, reason in outcome.refused.items()
        ]
        if outcome.found:
            parts.append(f"Found {_files(len(outcome.found))}.")
        elif searched and not parts:
            parts.append("No file still missing was found there.")
        parts.append(self._summary())
        self.status.setText(" ".join(parts))
