#!/usr/bin/env python3
"""Publish a verified Nuvio ARM64 Debian package to the private release repository."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "DougGrau/nuvio-arm"
REMOTE = "https://github.com/" + REPOSITORY + ".git"
API = "repos/" + REPOSITORY


def run(args, **kwargs):
    return subprocess.run([str(arg) for arg in args], check=True, text=True,
                          capture_output=True, **kwargs).stdout.strip()


def git(*args, **kwargs):
    return run(["git", "-C", ROOT, *args], **kwargs)


def api(path, payload=None, method="PATCH"):
    command = ["gh", "api", path]
    if payload is not None:
        command += ["--method", method, "--input", "-"]
    return json.loads(run(command, input=json.dumps(payload) if payload is not None else None))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def metadata(path):
    fields = run(["dpkg-deb", "--field", path, "Package", "Version", "Architecture"])
    result = dict(line.split(": ", 1) for line in fields.splitlines())
    if result.get("Package") != "nuvio-desktop-arm64" or result.get("Architecture") != "arm64":
        raise ValueError("Expected a nuvio-desktop-arm64 package for arm64")
    run(["dpkg", "--validate-version", result["Version"]])
    expected = f'nuvio-desktop-arm64_{result["Version"]}_arm64.deb'
    if path.name != expected:
        raise ValueError(f"Expected the package filename {expected}")
    return result


def tag_for(version):
    # Percent encoding is injective for Debian versions and valid in Git refs.
    return "v" + quote(version, safe=".+-").replace("~", "%7E")


def list_releases():
    releases = []
    page = 1
    while True:
        batch = api(f"{API}/releases?per_page=100&page={page}")
        releases.extend(batch)
        if len(batch) < 100:
            return releases
        page += 1


def source_snapshot(version):
    """Record current nonignored source without changing HEAD or the user's index."""
    head = git("rev-parse", "HEAD")
    with tempfile.TemporaryDirectory() as directory:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / "index"))
        git("read-tree", head, env=env)
        git("add", "--all", "--", ".", env=env)
        tree = git("write-tree", env=env)
    if tree == git("rev-parse", head + "^{tree}"):
        return head
    return git("commit-tree", tree, "-p", head,
               input=f"Record ARM package sources for {version}\n")


def expected_notes(version, checksum, source):
    return (
        f"Nuvio ARM {version}\n\n"
        "Ubuntu Linux ARM64 installer, assembled from the prepared application image.\n\n"
        f"Debian-Version: {version}\n"
        f"SHA-256: {checksum}\n"
        f"Source-Snapshot: {source}\n\n"
        "The source snapshot records the project at publication time. "
        "The ARM build prerequisites and packaging instructions are in arm64/README.md.\n"
    )


def release_version(release):
    for line in (release.get("body") or "").splitlines():
        if line.startswith("Debian-Version: "):
            return line.removeprefix("Debian-Version: ")
    return None


def is_newest(version, releases):
    for release in releases:
        other = release_version(release)
        if not other or release["draft"]:
            continue
        code = subprocess.run(["dpkg", "--compare-versions", version, "lt", other],
                              check=False).returncode
        if code == 0:
            return False
        if code != 1:
            raise ValueError("Invalid Debian version in the existing release metadata")
    return True


def verify_asset(asset, path):
    if asset.get("state") != "uploaded" or asset["size"] != path.stat().st_size:
        raise ValueError(f"Incomplete or different remote asset {path.name}")
    expected = "sha256:" + digest(path)
    recorded = asset.get("digest")
    if recorded:
        if recorded != expected:
            raise ValueError(f"Different bytes already published as {path.name}")
        return
    # Older GitHub responses may omit digest. Hash the authenticated download.
    command = ["gh", "api", f'{API}/releases/assets/{asset["id"]}',
               "--header", "Accept: application/octet-stream"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        actual = hashlib.file_digest(process.stdout, "sha256").hexdigest()
        error = process.stderr.read().decode(errors="replace")
        if process.wait():
            raise RuntimeError(error)
    if "sha256:" + actual != expected:
        raise ValueError(f"Different bytes already published as {path.name}")


def uploaded_asset(release_id, name):
    for attempt in range(5):
        assets = api(f"{API}/releases/{release_id}/assets?per_page=100")
        asset = next((item for item in assets if item["name"] == name), None)
        if asset and asset.get("state") == "uploaded":
            return asset
        time.sleep(1)
    raise RuntimeError(f"GitHub has not confirmed the upload of {name}; retry publication")


def upload_asset(release_id, path):
    """Resolve the exact release before gh uploads with its own host authentication."""
    release = api(f"{API}/releases/{release_id}")
    tag = release["tag_name"]
    expected_url = f"https://api.github.com/{API}/releases/{release_id}"
    # Some gh versions unescape percent-encoded tags before constructing the API
    # request. Try the literal tag first, then preserve its percent characters.
    # Verify both the tag AND release ID before allowing either form to upload.
    for candidate in dict.fromkeys((tag, tag.replace("%", "%25"))):
        try:
            resolved = json.loads(run(["gh", "release", "view", candidate,
                                       "--repo", REPOSITORY, "--json", "tagName,apiUrl"]))
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or "").lower()
            if "release not found" in detail or "http 404" in detail:
                continue
            raise
        if resolved.get("tagName") != tag or resolved.get("apiUrl") != expected_url:
            continue
        # Keep credential resolution and uploads.github.com authentication in gh.
        # Omitting --clobber preserves existing immutable release assets.
        run(["gh", "release", "upload", candidate, path, "--repo", REPOSITORY])
        return uploaded_asset(release_id, path.name)
    raise ValueError("GitHub CLI could not resolve the exact release for upload")


def publish(artifact):
    info = metadata(artifact)
    version = info["Version"]
    tag = tag_for(version)
    git("check-ref-format", "refs/tags/" + tag)
    repo = api(API)
    if not repo["private"] or repo["full_name"] != REPOSITORY:
        raise ValueError("The configured Nuvio release repository must be private")
    gitdir = Path(git("rev-parse", "--absolute-git-dir"))
    with (gitdir / "nuvio-release.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # The private upload copy cannot be replaced by another local build.
        with tempfile.TemporaryDirectory(prefix="nuvio-release-") as directory:
            package = Path(directory) / artifact.name
            shutil.copyfile(artifact, package)
            if metadata(package) != info:
                raise ValueError("The package changed while preparing its upload. Retry publication.")
            checksum = digest(package)
            local_checksum = f"{checksum}  {artifact.name}\n"
            # GitHub rewrites '~' in asset names. Select a stable download name
            # before uploading so the downloadable checksum names the real asset.
            asset_name = package.name.replace("~", "-").replace(":", "-")
            renamed = package.with_name(asset_name)
            package.rename(renamed)
            package = renamed
            checksum_file = package.with_name(package.name + ".sha256")
            checksum_file.write_text(f"{checksum}  {package.name}\n")
            checksum_tmp = artifact.with_name(artifact.name + ".sha256.tmp")
            checksum_tmp.write_text(local_checksum)
            checksum_tmp.replace(artifact.with_name(artifact.name + ".sha256"))
            releases = list_releases()
            release = next((item for item in releases if item["tag_name"] == tag), None)
            if release:
                if release_version(release) != version or f"SHA-256: {checksum}\n" not in release["body"]:
                    raise ValueError("This version already has different package bytes. Increment the Debian version.")
            else:
                receipts = gitdir / "nuvio-releases"
                receipts.mkdir(exist_ok=True)
                receipt = receipts / (hashlib.sha256(version.encode()).hexdigest() + ".json")
                if receipt.exists():
                    saved = json.loads(receipt.read_text())
                    if saved["sha256"] != checksum:
                        raise ValueError("A previous publication of this version used different bytes")
                    source = saved["source"]
                else:
                    source = source_snapshot(version)
                    receipt.write_text(json.dumps({"source": source, "sha256": checksum}) + "\n")
                git("update-ref", "refs/nuvio-releases/" + receipt.stem, source)
                # An ordinary push refuses to replace a conflicting remote tag.
                run(["git", "-C", ROOT, "push", REMOTE, source + ":refs/tags/" + tag])
                release = api(f"{API}/releases", {
                    "tag_name": tag, "target_commitish": source, "draft": True,
                    "name": "Nuvio ARM " + version,
                    "body": expected_notes(version, checksum, source),
                }, method="POST")
            for path in (package, checksum_file):
                assets = api(f'{API}/releases/{release["id"]}/assets?per_page=100')
                asset = next((item for item in assets if item["name"] == path.name), None)
                if asset is not None and asset.get("state") != "uploaded" and release["draft"]:
                    # GitHub leaves a zero-byte starter asset after some failed uploads.
                    run(["gh", "api", "--method", "DELETE", f'{API}/releases/assets/{asset["id"]}'])
                    asset = None
                if asset is None:
                    if not release["draft"]:
                        raise ValueError(f"Published release is missing {path.name}")
                    asset = upload_asset(release["id"], path)
                verify_asset(asset, path)
            newest = is_newest(version, list_releases())
            if release["draft"]:
                release = api(f'{API}/releases/{release["id"]}',
                              {"draft": False, "make_latest": "true" if newest else "false"})
            print("Verified private release " + release["html_url"])
            return release["html_url"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    args = parser.parse_args()
    artifact = args.artifact.resolve(strict=True)
    try:
        publish(artifact)
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
        detail = error.stderr if isinstance(error, subprocess.CalledProcessError) else str(error)
        print(f"Release publication failed. {detail}", file=sys.stderr)
        print(f"Local package retained at {artifact}", file=sys.stderr)
        import shlex
        print("Retry with " + shlex.join([sys.executable, str(Path(__file__).resolve()), str(artifact)]), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
