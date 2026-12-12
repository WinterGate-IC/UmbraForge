"""Safe updater: version comparison, asset selection, checksums, verification."""

from __future__ import annotations

import hashlib

import pytest

from umbraforge import updater


def _release_json(name="UmbraForge-Setup-0.1.8.exe", digest=None):
    assets = [
        {
            "name": "UmbraForge-0.1.8-windows-x64.zip",
            "browser_download_url": "https://example.test/portable.zip",
            "size": 123,
            "digest": "sha256:" + "a" * 64,
        },
        {
            "name": name,
            "browser_download_url": "https://example.test/setup.exe",
            "size": 456,
            "digest": ("sha256:" + digest) if digest else None,
        },
        {
            "name": "UmbraForge-0.1.8-SHA256SUMS.txt",
            "browser_download_url": "https://example.test/SHA256SUMS.txt",
            "size": 80,
        },
    ]
    return {
        "tag_name": "v0.1.8",
        "html_url": "https://example.test/release",
        "body": "notes",
        "prerelease": False,
        "assets": assets,
    }


def test_parse_version_and_newer():
    assert updater.parse_version("v0.1.8") == (0, 1, 8)
    assert updater.parse_version("0.1.8-beta") == (0, 1, 8)
    assert updater.parse_version("") == ()
    assert updater.is_newer("0.1.8", "0.1.7")
    assert updater.is_newer("v0.2", "0.1.9")
    assert not updater.is_newer("0.1.7", "0.1.7")
    assert not updater.is_newer("0.1.6", "0.1.7")
    assert not updater.is_newer("garbage", "0.1.7")


def test_release_selects_assets_and_digest():
    release = updater.release_from_json(_release_json(digest="b" * 64))
    assert release.version == "0.1.8"
    assert release.setup is not None
    assert release.setup.name.endswith("Setup-0.1.8.exe")
    assert release.setup.sha256 == "b" * 64
    assert release.portable is not None
    assert release.checksums is not None
    assert release.preferred() is release.setup


def test_parse_sha256sums():
    text = (
        "# generated\n"
        + "a" * 64 + "  UmbraForge-0.1.8-windows-x64.zip\n"
        + "B" * 64 + " *UmbraForge-Setup-0.1.8.exe\n"
        + "not-a-hash  ignored.bin\n"
    )
    table = updater.parse_sha256sums(text)
    assert table["UmbraForge-0.1.8-windows-x64.zip"] == "a" * 64
    assert table["UmbraForge-Setup-0.1.8.exe"] == "b" * 64
    assert "ignored.bin" not in table


def test_resolve_checksum_from_published_asset(tmp_path):
    payload = tmp_path / "payload.bin"
    payload.write_bytes(b"hello")
    digest = hashlib.sha256(b"hello").hexdigest()
    sums = tmp_path / "SHA256SUMS.txt"
    sums.write_text(f"{digest}  payload.bin\n", encoding="utf-8")
    asset = updater.Asset("payload.bin", payload.as_uri(), 5)
    checksums = updater.Asset("SHA256SUMS.txt", sums.as_uri(), sums.stat().st_size)
    release = updater.Release("0.1.8", "v0.1.8", "", "", (asset, checksums))
    assert updater.resolve_checksum(asset, release) == digest


def test_download_asset_verifies_and_rejects_mismatch(tmp_path):
    source = tmp_path / "payload.bin"
    source.write_bytes(b"hello")
    digest = hashlib.sha256(b"hello").hexdigest()
    asset = updater.Asset("payload.bin", source.as_uri(), 5)
    good = tmp_path / "good.bin"
    updater.download_asset(asset, good, digest)
    assert good.read_bytes() == b"hello"

    bad = tmp_path / "bad.bin"
    with pytest.raises(updater.UpdateError, match="mismatch"):
        updater.download_asset(asset, bad, "0" * 64)
    assert not bad.exists()
    assert not bad.with_name(bad.name + ".part").exists()


def test_download_requires_a_checksum(tmp_path):
    source = tmp_path / "payload.bin"
    source.write_bytes(b"hello")
    asset = updater.Asset("payload.bin", source.as_uri(), 5)
    with pytest.raises(updater.UpdateError, match="checksum"):
        updater.download_asset(asset, tmp_path / "out.bin", "")


def test_download_rejects_plain_http():
    asset = updater.Asset("payload.bin", "http://example.test/payload.bin", 5)
    with pytest.raises(updater.UpdateError, match="HTTPS"):
        updater.download_asset(asset, "out.bin", "a" * 64)
