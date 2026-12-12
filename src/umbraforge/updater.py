"""Safe GitHub release updater for UmbraForge.

Design rules:
  * HTTPS only (``file://`` is accepted solely for tests).
  * the release asset must publish a SHA-256 digest, or a checksum asset must
    provide one; an unverifiable download is refused.
  * downloads are streamed to ``.part`` and atomically moved only after the
    hash matches.
  * nothing is executed automatically; the UI only offers the verified file.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .branding import VERSION

REPO = "WinterGate-IC/UmbraForge"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
MAX_DOWNLOAD = 1_500_000_000  # 1.5 GB hard ceiling
CHUNK = 1024 * 1024
_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")


class UpdateError(RuntimeError):
    """A user-presentable update failure."""


@dataclass(frozen=True)
class Asset:
    name: str
    url: str
    size: int = 0
    sha256: str = ""

    @property
    def is_setup(self) -> bool:
        name = self.name.lower()
        return name.endswith(".exe") and "setup" in name

    @property
    def is_portable(self) -> bool:
        name = self.name.lower()
        return name.endswith(".zip") and "windows" in name

    @property
    def is_checksums(self) -> bool:
        name = self.name.lower()
        return "sha256" in name or "checksum" in name


@dataclass(frozen=True)
class Release:
    version: str
    tag: str
    page_url: str
    notes: str
    assets: tuple[Asset, ...]
    prerelease: bool = False

    def first(self, predicate: Callable[[Asset], bool]) -> Asset | None:
        return next((asset for asset in self.assets if predicate(asset)), None)

    @property
    def setup(self) -> Asset | None:
        return self.first(lambda asset: asset.is_setup)

    @property
    def portable(self) -> Asset | None:
        return self.first(lambda asset: asset.is_portable)

    @property
    def checksums(self) -> Asset | None:
        return self.first(lambda asset: asset.is_checksums)

    def preferred(self) -> Asset | None:
        if os.name == "nt":
            return self.setup or self.portable
        return self.portable or self.setup


def parse_version(text: str) -> tuple[int, ...]:
    """Parse ``v0.1.8`` / ``0.1.8-beta`` into a comparable tuple."""
    match = re.match(r"\s*[vV]?(\d+(?:\.\d+)*)", str(text or ""))
    if not match:
        return ()
    return tuple(int(part) for part in match.group(1).split("."))


def is_newer(candidate: str, current: str = VERSION) -> bool:
    left, right = parse_version(candidate), parse_version(current)
    if not left or not right:
        return False
    width = max(len(left), len(right))
    return left + (0,) * (width - len(left)) > right + (0,) * (width - len(right))


def _digest(asset: dict) -> str:
    for key in ("digest", "sha256"):
        value = str(asset.get(key) or "").strip()
        if value.lower().startswith("sha256:"):
            value = value.split(":", 1)[1]
        if _SHA256.match(value):
            return value.lower()
    return ""


def release_from_json(data: dict) -> Release:
    assets = tuple(
        Asset(
            name=str(item.get("name") or ""),
            url=str(item.get("browser_download_url") or ""),
            size=int(item.get("size") or 0),
            sha256=_digest(item),
        )
        for item in data.get("assets") or []
        if item.get("browser_download_url")
    )
    tag = str(data.get("tag_name") or data.get("name") or "")
    return Release(
        version=tag.lstrip("vV"),
        tag=tag,
        page_url=str(data.get("html_url") or ""),
        notes=str(data.get("body") or ""),
        assets=assets,
        prerelease=bool(data.get("prerelease") or data.get("draft")),
    )


def _headers(token: str | None = None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"UmbraForge/{VERSION}",
    }
    token = token or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def check_for_update(current: str = VERSION, timeout: int = 15,
                     token: str | None = None,
                     allow_prerelease: bool = False) -> tuple[Release, bool]:
    request = urllib.request.Request(API_LATEST, headers=_headers(token))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("No published release was found for UmbraForge.") from exc
        if exc.code in (403, 429):
            raise UpdateError("GitHub rate limit reached. Try again in a few minutes.") from exc
        raise UpdateError(f"GitHub returned HTTP {exc.code}.") from exc
    except urllib.error.URLError as exc:
        raise UpdateError(f"Could not reach GitHub: {exc.reason}") from exc
    except (ValueError, OSError) as exc:
        raise UpdateError(f"Could not read the GitHub response: {exc}") from exc

    release = release_from_json(data)
    if release.prerelease and not allow_prerelease:
        return release, False
    return release, is_newer(release.version, current)


def parse_sha256sums(text: str) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) >= 2 and _SHA256.match(parts[0]):
            hashes[parts[-1].lstrip("*").strip()] = parts[0].lower()
    return hashes


def _read_text(url: str, timeout: int = 20, token: str | None = None,
               limit: int = 2_000_000) -> str:
    if not _safe_url(url):
        raise UpdateError("Refusing a non-HTTPS download URL.")
    request = urllib.request.Request(url, headers=_headers(token))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        raise UpdateError(f"Checksum download failed: HTTP {exc.code}.") from exc
    except urllib.error.URLError as exc:
        raise UpdateError(f"Checksum download failed: {exc.reason}") from exc
    if len(payload) > limit:
        raise UpdateError("Checksum file is unexpectedly large.")
    return payload.decode("utf-8", errors="replace")


def resolve_checksum(asset: Asset, release: Release, timeout: int = 20,
                     token: str | None = None) -> str:
    """Return the SHA-256 for *asset*, or raise if none can be trusted."""
    if asset.sha256:
        return asset.sha256
    checksums = release.checksums
    if checksums is None:
        raise UpdateError(
            "This release does not publish a SHA-256 checksum for the installer.")
    text = _read_text(checksums.url, timeout=timeout, token=token)
    table = parse_sha256sums(text)
    digest = table.get(asset.name) or table.get(Path(asset.name).name)
    if not digest:
        raise UpdateError(
            f"No SHA-256 entry for {asset.name} in the published checksums.")
    return digest


def _safe_url(url: str) -> bool:
    return url.startswith("https://") or url.startswith("file://")


def download_asset(asset: Asset, destination: Path, expected_sha256: str,
                   timeout: int = 30,
                   progress: Callable[[int, int], None] | None = None,
                   token: str | None = None) -> Path:
    """Stream *asset* to *destination* and verify it before publishing it."""
    if not _safe_url(asset.url):
        raise UpdateError("Refusing a non-HTTPS download URL.")
    if not _SHA256.match(expected_sha256 or ""):
        raise UpdateError("A valid SHA-256 checksum is required before download.")
    if asset.size > MAX_DOWNLOAD:
        raise UpdateError("The release asset is larger than the 1.5 GB safety limit.")

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_name(destination.name + ".part")
    if part.exists():
        part.unlink()

    request = urllib.request.Request(asset.url, headers=_headers(token))
    digest = hashlib.sha256()
    done = 0
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            total = int(response.headers.get("Content-Length") or asset.size or 0)
            with part.open("wb") as handle:
                while True:
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    done += len(chunk)
                    if done > MAX_DOWNLOAD:
                        raise UpdateError("Download exceeded the 1.5 GB safety limit.")
                    digest.update(chunk)
                    handle.write(chunk)
                    if progress is not None:
                        progress(done, total)
        if total and done != total:
            raise UpdateError(f"Download ended early ({done} of {total} bytes).")
        actual = digest.hexdigest()
        if actual.lower() != expected_sha256.lower():
            raise UpdateError("SHA-256 mismatch. The download was discarded.")
        os.replace(part, destination)
    except urllib.error.HTTPError as exc:
        raise UpdateError(f"Download failed: HTTP {exc.code}.") from exc
    except urllib.error.URLError as exc:
        raise UpdateError(f"Download failed: {exc.reason}") from exc
    finally:
        if part.exists():
            part.unlink()
    return destination
