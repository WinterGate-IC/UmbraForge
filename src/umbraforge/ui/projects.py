"""The project explorer: one window for listing, opening, removing and deleting
UmbraForge projects."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


def discover_projects(root: Path) -> list[Path]:
    """Return .umbra projects found under *root* (non-destructive)."""
    found: list[Path] = []
    try:
        root = Path(root).expanduser()
        if not root.exists():
            return found
        for path in root.rglob("*.umbra"):
            if path.is_file():
                found.append(path)
    except OSError:
        pass
    return sorted(set(found), key=lambda p: p.name.lower())


class ProjectExplorerDialog(QWidget):
    def __init__(self, parent, on_open: Callable[[str], None]) -> None:
        super().__init__(parent)
        self._on_open = on_open
        self._paths: list[Path] = []

        self.setWindowTitle("Project explorer")
        self.resize(760, 480)
        self.setMinimumSize(560, 360)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        header = QLabel("Project explorer")
        header.setStyleSheet("font-size: 17px; font-weight: 700;")
        layout.addWidget(header)
        sub = QLabel("List, open, remove or delete projects. "
                     "Deleting is permanent.")
        sub.setWordWrap(True)
        layout.addWidget(sub)

        self.root_edit = QLineEdit(str(Path.home() / "Documents" / "UmbraForge"))
        self.root_edit.setToolTip("Folder to scan for .umbra projects")
        layout.addWidget(self.root_edit)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.browse_btn = QPushButton("Browse\u2026")
        self.browse_btn.clicked.connect(self._browse)
        buttons.addWidget(self.browse_btn)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.refresh)
        buttons.addWidget(self.refresh_btn)
        buttons.addStretch(1)
        self.open_btn = QPushButton("Open")
        self.open_btn.setObjectName("primary")
        self.open_btn.clicked.connect(self._open_selected)
        buttons.addWidget(self.open_btn)
        self.remove_btn = QPushButton("Remove from list")
        self.remove_btn.clicked.connect(self._remove_selected)
        buttons.addWidget(self.remove_btn)
        self.delete_btn = QPushButton("Delete from disk")
        self.delete_btn.clicked.connect(self._delete_selected)
        buttons.addWidget(self.delete_btn)
        layout.addLayout(buttons)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Name", "Modified", "Path"])
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.doubleClicked.connect(self._open_selected)
        layout.addWidget(self.table, 1)

        self.status = QLabel("")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.refresh()

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Project folder")
        if folder:
            self.root_edit.setText(folder)
            self.refresh()

    def refresh(self) -> None:
        root = Path(self.root_edit.text().strip()).expanduser()
        paths = discover_projects(root)
        # merge recent projects too
        try:
            recent = self.parent().window()._recent_paths() if hasattr(
                self.parent(), "window") else []
        except Exception:
            recent = []
        for path in recent:
            if path.exists() and path not in paths:
                paths.insert(0, path)
        self._paths = paths
        self.table.setRowCount(0)
        for path in paths:
            row = self.table.rowCount()
            self.table.insertRow(row)
            name = QTableWidgetItem(path.stem or path.name)
            name.setData(Qt.ItemDataRole.UserRole, str(path))
            try:
                modified = datetime.fromtimestamp(path.stat().st_mtime).strftime(
                    "%Y-%m-%d %H:%M")
            except OSError:
                modified = ""
            self.table.setItem(row, 0, name)
            self.table.setItem(row, 1, QTableWidgetItem(modified))
            self.table.setItem(row, 2, QTableWidgetItem(str(path)))
        count = self.table.rowCount()
        self.status.setText(f"{count} project{'s' if count != 1 else ''} found.")
        if count:
            self.table.selectRow(0)

    def _selected_path(self) -> Path | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        if item is None:
            return None
        return Path(item.data(Qt.ItemDataRole.UserRole))

    def _open_selected(self) -> None:
        path = self._selected_path()
        if path is None:
            QMessageBox.information(self, "Open project", "Select a project first.")
            return
        if not path.exists():
            QMessageBox.warning(self, "Open project", "That project no longer exists.")
            self.refresh()
            return
        self._on_open(str(path))
        self.close()

    def _remove_selected(self) -> None:
        path = self._selected_path()
        if path is None:
            return
        answer = QMessageBox.question(
            self, "Remove from list",
            f"Remove '{path.name}' from the recent list?\n"
            "The file on disk is not deleted.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            window = self.parent().window()
            if hasattr(window, "_forget_project"):
                window._forget_project(path)
        except Exception:
            pass
        self.refresh()

    def _delete_selected(self) -> None:
        path = self._selected_path()
        if path is None:
            return
        answer = QMessageBox.question(
            self, "Delete project",
            f"Permanently delete '{path.name}' and its paired files?\n"
            "This cannot be undone.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            path.unlink(missing_ok=True)
            sidecar = path.with_suffix(".umbra")
            if sidecar != path and sidecar.exists():
                sidecar.unlink()
        except OSError as exc:
            QMessageBox.warning(self, "Delete project", str(exc))
            return
        try:
            window = self.parent().window()
            if hasattr(window, "_forget_project"):
                window._forget_project(path)
        except Exception:
            pass
        self.refresh()
        self.status.setText(f"Deleted {path.name}.")
