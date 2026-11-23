#!/usr/bin/env python3
"""Add a verified Windows ARM64 installer to its existing private Linux ARM64 release."""
import argparse
import fcntl
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

import publish_release as linux

MANIFEST = "Nuvio/windows-arm64-build.json"
SECTION_START = "<!-- nuvio-windows-arm64:start -->"
SECTION_END = "<!-- nuvio-windows-arm64:end -->"
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
GIT_SHA = re.compile(r"[0-9a-f]{40}\Z")


def safe_asset_version(version):
    return version.replace("~", "-").replace(":", "-")


def expected_filename(version):
    return f"Nuvio-{safe_asset_version(version)}-windows-arm64-setup.exe"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_version(version):
    require(isinstance(version, str) and version and
            not any(character in version for character in ("/", "\\", "\n", "\r", "\0")),
            "Invalid release version")
    linux.run(["dpkg", "--validate-version", version])


def archive_metadata(artifact):
    """Hash the complete payload; no ZIP entry is extracted or executed."""
    with zipfile.ZipFile(artifact) as archive:
        members = archive.infolist()
        paths = set()
        for member in members:
            path = member.filename
            parts = PurePosixPath(path).parts
            require(path and "\\" not in path and not path.startswith("/") and
                    not any(part in (".", "..") or ":" in part for part in path.split("/") if part) and
                    parts[0] == "Nuvio" and
                    PurePosixPath(path).as_posix() == path.rstrip("/"),
                    f"Unsafe archive member: {path}")
            key = path.rstrip("/").casefold()
            require(key not in paths, f"Duplicate Windows archive path: {path}")
            paths.add(key)
            mode = member.external_attr >> 16
            require(not stat.S_ISLNK(mode), f"Archive symlinks are not supported: {path}")
            require(not member.flag_bits & 1, f"Encrypted ZIP member: {path}")
        info = archive.getinfo(MANIFEST)
        require(info.file_size <= 4 * 1024 * 1024, "Build manifest is too large")
        metadata = json.loads(archive.read(info))
        validate_manifest(metadata)
        require(artifact.name == f"Nuvio-{safe_asset_version(metadata['version'])}-windows-arm64.zip",
                "Expected archive filename for the legacy Windows ZIP")
        expected = metadata["files"]
        actual = {}
        for member in members:
            if member.is_dir() or member.filename == MANIFEST:
                continue
            relative = member.filename.removeprefix("Nuvio/")
            with archive.open(member) as stream:
                actual[relative] = hashlib.file_digest(stream, "sha256").hexdigest()
        require(expected == actual, "Windows ZIP payload does not match its build manifest")
        return metadata


def validate_manifest(metadata):
    require(isinstance(metadata, dict), "Expected a build manifest object")
    require(metadata.get("schema_version") == 1, "Unsupported build manifest schema")
    require(metadata.get("platform") == "windows" and metadata.get("architecture") == "arm64",
            "Expected a Windows ARM64 build")
    require(metadata.get("verification") == {"level": "static", "windows_arm64_runtime_tested": False},
            "Expected explicit static-only verification metadata for this Windows build")
    version = metadata.get("version")
    validate_version(version)
    for field in ("source_commit", "source_tree"):
        require(isinstance(metadata.get(field), str) and GIT_SHA.fullmatch(metadata[field]),
                f"Invalid {field} in build manifest")
    expected = metadata.get("files")
    require(isinstance(expected, dict) and expected, "Build manifest must list all payload files")
    require(all(isinstance(value, str) and SHA256.fullmatch(value) for value in expected.values()),
            "Invalid payload SHA-256 in build manifest")


def installer_metadata(artifact, sevenzip="7z"):
    """Verify the embedded payload without executing Windows setup."""
    artifact = artifact.resolve(strict=True)
    listing = linux.run([sevenzip, "l", "-slt", "-sccUTF-8", artifact])
    header, separator, members = listing.partition("\n----------\n")
    require(separator and "Type = Nsis" in header.splitlines(), "Expected an NSIS installer")
    paths = set()
    aliases = set()
    for line in members.splitlines():
        if not line.startswith("Path = "):
            continue
        name = line.removeprefix("Path = ")
        parts = name.split("/")
        require(all(re.fullmatch(r"[A-Za-z0-9_+()., @=$-]+", part)
                    and part not in (".", "..") and not part.endswith((" ", "."))
                    for part in parts)
                and PurePosixPath(name).as_posix() == name,
                f"Unsafe installer member: {name}")
        require(name.casefold() not in aliases, f"Duplicate installer member: {name}")
        aliases.add(name.casefold())
        paths.add(name)
    manifest = "windows-arm64-build.json"
    helpers = {"Uninstall.exe", "$PLUGINSDIR/System.dll", "$PLUGINSDIR/nsDialogs.dll",
               "$PLUGINSDIR/modern-wizard.bmp"}
    require({manifest, "Nuvio.exe", "runtime/bin/java.exe", "Uninstall.exe"} <= paths,
            "Installer is missing its manifest, application, runtime or uninstaller")
    with tempfile.TemporaryDirectory(prefix="nuvio-installer-verify-") as directory:
        root = Path(directory)
        subprocess.run([sevenzip, "x", "-y", "-bso0", f"-o{directory}", str(artifact)], check=True)
        extracted = set()
        for file in root.rglob("*"):
            require(not file.is_symlink(), f"Unexpected installer symlink: {file}")
            if file.is_file():
                extracted.add(file.relative_to(root).as_posix())
        require(paths == extracted, "Extracted installer files differ from listing")
        marker = root / manifest
        require(marker.stat().st_size <= 4 * 1024 * 1024, "Build manifest is too large")
        metadata = json.loads(marker.read_text(encoding="utf-8"))
        validate_manifest(metadata)
        require(artifact.name == expected_filename(metadata["version"]),
                f"Expected installer filename {expected_filename(metadata['version'])}")
        for name in ("Nuvio.exe", "runtime/bin/java.exe"):
            with (root / name).open("rb") as binary:
                require(binary.read(2) == b"MZ", f"Missing executable header: {name}")
                binary.seek(60)
                binary.seek(int.from_bytes(binary.read(4), "little"))
                require(binary.read(6) == b"PE\0\0\x64\xaa", f"Expected ARM64 executable: {name}")
        payload = {name: linux.digest(root / name) for name in paths - helpers - {manifest}}
        require(metadata["files"] == payload, "Windows installer payload does not match its build manifest")
        return metadata


def release_notes(body, filename, checksum, metadata):
    """Preserve the original Linux notes and reject a changed Windows publication."""
    block = (
        f"{SECTION_START}\n"
        "## Windows ARM64\n\n"
        f"Windows 11 ARM64 setup: `{filename}`. Run the installer and then open Nuvio ARM from Start.\n"
        "The Linux ARM64 installer remains available in this same release.\n\n"
        "Verification at packaging: installer payload hashes and native architecture checks. "
        "Windows ARM64 runtime and playback are untested.\n\n"
        f"Windows-Version: {metadata['version']}\n"
        f"Windows-SHA-256: {checksum}\n"
        f"Windows-Source-Snapshot: {metadata['source_commit']}\n"
        f"Windows-Source-Tree: {metadata['source_tree']}\n\n"
        "The Windows port has its own source snapshot; the original Linux tag and installer are preserved.\n"
        f"[Windows build instructions and runtime requirements](https://github.com/{linux.REPOSITORY}/blob/{metadata['source_commit']}/arm64/windows/README.md).\n"
        f"{SECTION_END}"
    )
    require(body.count(SECTION_START) == body.count(SECTION_END) <= 1,
            "Malformed Windows release notes")
    if SECTION_START in body:
        start = body.index(SECTION_START)
        end = body.index(SECTION_END) + len(SECTION_END)
        require(body[start:end] == block,
                "This version already has different Windows metadata. Use a new release version.")
        return body
    return body.rstrip() + "\n\n" + block + "\n"


def require_linux_release(release, version):
    require(not release["draft"], "Publish and verify the Linux release before adding Windows")
    require(linux.release_version(release) == version, "Linux release version does not match Windows")
    body = release.get("body") or ""
    hashes = [line.removeprefix("SHA-256: ") for line in body.splitlines()
              if line.startswith("SHA-256: ")]
    require(len(hashes) == 1 and SHA256.fullmatch(hashes[0]), "Missing Linux release checksum metadata")
    deb_name = f"nuvio-desktop-arm64_{safe_asset_version(version)}_arm64.deb"
    assets = {item["name"]: item for item in release.get("assets", [])}
    for name in (deb_name, deb_name + ".sha256"):
        asset = assets.get(name)
        require(asset and asset.get("state") == "uploaded" and asset.get("size", 0) > 0,
                f"Verified Linux release asset is missing: {name}")
    recorded = assets[deb_name].get("digest")
    require(recorded == "sha256:" + hashes[0], "Linux asset hash does not match release metadata")
    return {name: {field: assets[name].get(field)
                   for field in ("id", "name", "state", "size", "digest")}
            for name in (deb_name, deb_name + ".sha256")}


def upload_immutable(release, path):
    assets = linux.api(f'{linux.API}/releases/{release["id"]}/assets?per_page=100')
    asset = next((item for item in assets if item["name"] == path.name), None)
    if asset is None:
        # No --clobber: a second publisher or a conflicting existing file fails safely.
        asset = linux.upload_asset(release["id"], path)
    linux.verify_asset(asset, path)


def publish(artifact, sevenzip="7z"):
    metadata = installer_metadata(artifact, sevenzip)
    version = metadata["version"]
    tag = linux.tag_for(version)
    repository = linux.api(linux.API)
    require(repository["private"] and repository["full_name"] == linux.REPOSITORY,
            "The configured Nuvio release repository must be private")
    source = linux.api(f'{linux.API}/git/commits/{metadata["source_commit"]}')
    require(source["sha"] == metadata["source_commit"] and
            source["tree"]["sha"] == metadata["source_tree"],
            "Push the exact Windows build source commit and tree before publication")
    gitdir = Path(linux.git("rev-parse", "--absolute-git-dir"))
    with (gitdir / "nuvio-release.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with tempfile.TemporaryDirectory(prefix="nuvio-windows-release-") as directory:
            package = Path(directory) / artifact.name
            shutil.copyfile(artifact, package)
            require(installer_metadata(package, sevenzip) == metadata, "Windows installer changed while staging its upload")
            checksum = linux.digest(package)
            checksum_file = package.with_name(package.name + ".sha256")
            checksum_file.write_text(f"{checksum}  {package.name}\n", encoding="utf-8")
            release = next((item for item in linux.list_releases() if item["tag_name"] == tag), None)
            require(release is not None, "Publish the matching Linux release before adding Windows")
            preserved = require_linux_release(release, version)
            body = release_notes(release.get("body") or "", package.name, checksum, metadata)
            # Validate any existing immutable bytes before uploading any missing files.
            for path in (package, checksum_file):
                existing = next((asset for asset in release.get("assets", []) if asset["name"] == path.name), None)
                if existing is not None:
                    linux.verify_asset(existing, path)
            for path in (package, checksum_file):
                upload_immutable(release, path)
            current = linux.api(f'{linux.API}/releases/{release["id"]}')
            require(require_linux_release(current, version) == preserved,
                    "Linux release assets changed during Windows publication; retry")
            # Re-read the body to preserve notes edited by another publisher meanwhile.
            body = release_notes(current.get("body") or "", package.name, checksum, metadata)
            if body != current.get("body"):
                current = linux.api(f'{linux.API}/releases/{release["id"]}', {"body": body})
            if linux.digest(artifact) != checksum:
                raise ValueError("Published installer was verified, but the local file changed during upload; "
                                 "local checksum was not written")
            local_checksum = artifact.with_name(artifact.name + ".sha256")
            local_checksum.write_text(checksum_file.read_text(), encoding="utf-8")
            print("Verified Windows and Linux ARM64 release " + current["html_url"])
            return current["html_url"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--sevenzip", default="7z")
    args = parser.parse_args()
    try:
        publish(args.artifact.resolve(strict=True), args.sevenzip)
    except (ValueError, KeyError, RuntimeError, OSError, zipfile.BadZipFile,
            subprocess.CalledProcessError) as error:
        detail = error.stderr if isinstance(error, subprocess.CalledProcessError) else str(error)
        print(f"Windows release publication failed. {detail}", file=sys.stderr)
        print(f"Local installer retained at {args.artifact}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
