"""Threaded, non-blocking update dialog for the safe GitHub updater."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QThread, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from .. import branding
from ..updater import (
    Asset,
    Release,
    UpdateError,
    check_for_update,
    download_asset,
    resolve_checksum,
)


class _CheckWorker(QThread):
    done = Signal(object, object, str)

    def __init__(self, current: str, parent=None):
        super().__init__(parent)
        self.current = current

    def run(self) -> None:  # pragma: no cover - network timing
        try:
            release, newer = check_for_update(current=self.current)
        except UpdateError as exc:
            self.done.emit(None, None, str(exc))
        except Exception as exc:  # defensive: never kill the dialog
            self.done.emit(None, None, str(exc) or exc.__class__.__name__)
        else:
            self.done.emit(release, newer, "")


class _DownloadWorker(QThread):
    progress = Signal(int, int)
    done = Signal(object, str)

    def __init__(self, asset: Asset, release: Release, destination: Path,
                 parent=None):
        super().__init__(parent)
        self.asset = asset
        self.release = release
        self.destination = Path(destination)

    def run(self) -> None:  # pragma: no cover - network timing
        try:
            digest = resolve_checksum(self.asset, self.release)
            path = download_asset(
                self.asset, self.destination, digest,
                progress=self.progress.emit)
        except UpdateError as exc:
            self.done.emit(None, str(exc))
        except Exception as exc:
            self.done.emit(None, str(exc) or exc.__class__.__name__)
        else:
            self.done.emit(path, "")


class UpdateDialog(QDialog):
    """Check, verify, and optionally run a newer UmbraForge release."""

    def __init__(self, parent=None, current_version: str | None = None):
        super().__init__(parent)
        self.current = current_version or branding.VERSION
        self.release: Release | None = None
        self.asset: Asset | None = None
        self.downloaded: Path | None = None
        self._check_worker: _CheckWorker | None = None
        self._download_worker: _DownloadWorker | None = None

        self.setWindowTitle("UmbraForge updates")
        self.setMinimumWidth(640)
        self.setMinimumHeight(430)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        title = QLabel(f"UmbraForge {self.current}")
        title.setStyleSheet("font-size: 18px; font-weight: 700;")
        layout.addWidget(title)

        self.status = QLabel("Check GitHub for the latest release.")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)

        self.notes = QTextBrowser()
        self.notes.setOpenExternalLinks(False)
        self.notes.setMinimumHeight(170)
        self.notes.setPlaceholderText("Release notes appear here.")
        layout.addWidget(self.notes, 1)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setTextVisible(True)
        layout.addWidget(self.progress)

        row = QHBoxLayout()
        self.check_button = QPushButton("Check again")
        self.download_button = QPushButton("Download installer")
        self.page_button = QPushButton("Release page")
        self.run_button = QPushButton("Run installer")
        self.close_button = QPushButton("Close")
        self.download_button.setEnabled(False)
        self.page_button.setEnabled(False)
        self.run_button.setEnabled(False)
        row.addWidget(self.check_button)
        row.addWidget(self.download_button)
        row.addWidget(self.page_button)
        row.addWidget(self.run_button)
        row.addStretch(1)
        row.addWidget(self.close_button)
        layout.addLayout(row)

        self.check_button.clicked.connect(self.start_check)
        self.download_button.clicked.connect(self.start_download)
        self.page_button.clicked.connect(self.open_release_page)
        self.run_button.clicked.connect(self.run_installer)
        self.close_button.clicked.connect(self.accept)

        from PySide6.QtCore import QTimer

        QTimer.singleShot(0, self.start_check)

    # ------------------------------------------------------------- lifecycle
    def _busy(self) -> bool:
        return any(worker is not None and worker.isRunning()
                   for worker in (self._check_worker, self._download_worker))

    def closeEvent(self, event) -> None:
        if self._busy():
            QMessageBox.information(
                self, "Update",
                "Please wait for the current check or download to finish.")
            event.ignore()
            return
        super().closeEvent(event)

    # ----------------------------------------------------------------- check
    def start_check(self) -> None:
        if self._busy():
            return
        self.release = None
        self.asset = None
        self.downloaded = None
        self.check_button.setEnabled(False)
        self.download_button.setEnabled(False)
        self.page_button.setEnabled(False)
        self.run_button.setEnabled(False)
        self.progress.setVisible(False)
        self.notes.clear()
        self.status.setText("Checking GitHub for the latest release\u2026")
        worker = _CheckWorker(self.current, self)
        self._check_worker = worker
        worker.done.connect(self._check_done)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _check_done(self, release, newer, error) -> None:
        self.check_button.setEnabled(True)
        if error:
            self.status.setText(f"Update check failed: {error}")
            return
        self.release = release
        self.asset = release.preferred()
        if release.page_url:
            self.page_button.setEnabled(True)
        if not newer:
            self.status.setText(f"You are up to date (v{self.current}).")
            self.notes.setPlainText("No newer stable release is published.")
            return
        self.status.setText(
            f"UmbraForge {release.version} is available "
            f"(you have {self.current}).")
        self.notes.setPlainText(release.notes or "No release notes were provided.")
        if self.asset is None:
            self.status.setText(
                self.status.text()
                + " No Windows installer or package was attached to this release.")
            return
        label = ("Download installer" if self.asset.is_setup
                 else "Download package")
        self.download_button.setText(label)
        self.download_button.setEnabled(True)
        self.status.setText(
            self.status.text()
            + " The download is SHA-256 verified before it is offered.")

    # -------------------------------------------------------------- download
    def start_download(self) -> None:
        if self._busy() or self.release is None or self.asset is None:
            return
        location = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DownloadLocation)
        folder = Path(location) if location else Path.home() / "Downloads"
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.status.setText(f"Could not create the download folder: {exc}")
            return
        name = Path(self.asset.name).name or "UmbraForge-update"
        destination = folder / name
        if destination.exists():
            answer = QMessageBox.question(
                self, "Replace download",
                f"{destination.name} already exists. Replace it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.check_button.setEnabled(False)
        self.download_button.setEnabled(False)
        self.run_button.setEnabled(False)
        self.page_button.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.progress.setFormat("Starting download\u2026")
        self.status.setText("Downloading and verifying the release\u2026")
        worker = _DownloadWorker(self.asset, self.release, destination, self)
        self._download_worker = worker
        worker.progress.connect(self._download_progress)
        worker.done.connect(self._download_done)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _download_progress(self, done: int, total: int) -> None:
        if total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(min(done, total))
            self.progress.setFormat(
                f"{done / 1048576:.1f} / {total / 1048576:.1f} MB")
        else:
            self.progress.setRange(0, 0)
            self.progress.setFormat(f"{done / 1048576:.1f} MB")

    def _download_done(self, path, error) -> None:
        self.check_button.setEnabled(True)
        self.progress.setVisible(False)
        self.progress.setRange(0, 0)
        if error:
            self.status.setText(f"Download failed: {error}")
            if self.asset is not None:
                self.download_button.setEnabled(True)
            return
        self.downloaded = Path(path)
        self.status.setText(
            "Downloaded and SHA-256 verified:\n"
            f"{self.downloaded}")
        self.run_button.setEnabled(self.downloaded.is_file())
        if self.release is not None and self.release.page_url:
            self.page_button.setEnabled(True)

    # ------------------------------------------------------------------ run
    def run_installer(self) -> None:
        if self.downloaded is None or not self.downloaded.is_file():
            return
        answer = QMessageBox.question(
            self, "Run installer",
            f"Run the verified installer now?\n\n{self.downloaded}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            if os.name == "nt":
                os.startfile(str(self.downloaded))  # type: ignore[attr-defined]
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.downloaded)))
        except OSError as exc:
            QMessageBox.critical(self, "Update", f"Could not start the installer:\n{exc}")
            return
        self.status.setText("Installer launched.")

    def open_release_page(self) -> None:
        if self.release is not None and self.release.page_url:
            QDesktopServices.openUrl(QUrl(self.release.page_url))
