"""Publication safety checks; fixtures never contact GitHub or execute payloads."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import publish_windows_release as publisher


VERSION = "0.1.38~alpha+local1"
SOURCE = "1" * 40
TREE = "2" * 40
PAYLOAD = {"Nuvio.cmd": b"@echo off\r\n"}


def manifest():
    return {
        "schema_version": 1, "version": VERSION, "platform": "windows", "architecture": "arm64",
        "source_commit": SOURCE, "source_tree": TREE,
        "verification": {"level": "static", "windows_arm64_runtime_tested": False},
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in PAYLOAD.items()},
    }


def archive(path, metadata=None, payload=None):
    with zipfile.ZipFile(path, "w") as output:
        output.writestr(publisher.MANIFEST, json.dumps(metadata or manifest()))
        for name, data in (payload or PAYLOAD).items():
            output.writestr("Nuvio/" + name, data)
    return path


def linux_release():
    deb = "nuvio-desktop-arm64_0.1.38-alpha+local1_arm64.deb"
    return {
        "id": 7, "tag_name": publisher.linux.tag_for(VERSION), "draft": False,
        "html_url": "https://github.com/DougGrau/nuvio-arm/releases/tag/example",
        "body": f"Existing Linux notes\n\nDebian-Version: {VERSION}\nSHA-256: {'a' * 64}\n",
        "assets": [
            {"id": 1, "name": deb, "state": "uploaded", "size": 10, "digest": "sha256:" + "a" * 64},
            {"id": 2, "name": deb + ".sha256", "state": "uploaded", "size": 100, "digest": "sha256:" + "b" * 64},
        ],
    }


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "Nuvio-0.1.38-alpha+local1-windows-arm64.zip"

    def test_all_bytes_must_match_manifest(self):
        archive(self.path)
        self.assertEqual(publisher.archive_metadata(self.path), manifest())
        archive(self.path, payload={"Nuvio.cmd": b"changed"})
        with self.assertRaisesRegex(ValueError, "does not match"):
            publisher.archive_metadata(self.path)

    def test_unlisted_files_and_windows_path_aliases_rejected(self):
        for payload in (
            {**PAYLOAD, "extra.dll": b"not listed"},
            {**PAYLOAD, "nuvio.CMD": b"alias"},
            {**PAYLOAD, "../outside": b"escape"},
            {**PAYLOAD, "file:stream": b"alternate stream"},
            {**PAYLOAD, "/Nuvio.cmd": b"alias with doubled slash"},
        ):
            with self.subTest(payload=list(payload)):
                archive(self.path, payload=payload)
                with self.assertRaises(ValueError):
                    publisher.archive_metadata(self.path)

    def test_platform_and_filename_must_agree(self):
        metadata = manifest()
        metadata["architecture"] = "x64"
        archive(self.path, metadata)
        with self.assertRaisesRegex(ValueError, "Windows ARM64"):
            publisher.archive_metadata(self.path)
        archive(self.path)
        renamed = self.path.with_name("incorrect.zip")
        self.path.rename(renamed)
        with self.assertRaisesRegex(ValueError, "Expected archive filename"):
            publisher.archive_metadata(renamed)


class NotesTests(unittest.TestCase):
    def test_preserves_linux_notes_and_identical_retry(self):
        original = linux_release()["body"]
        updated = publisher.release_notes(original, "test.exe", "c" * 64, manifest())
        self.assertTrue(updated.startswith(original.rstrip() + "\n\n"))
        self.assertEqual(publisher.release_notes(updated, "test.exe", "c" * 64, manifest()), updated)
        with self.assertRaisesRegex(ValueError, "different Windows metadata"):
            publisher.release_notes(updated, "test.exe", "d" * 64, manifest())

    def test_linux_asset_identity_and_checksum_required(self):
        release = linux_release()
        self.assertEqual(len(publisher.require_linux_release(release, VERSION)), 2)
        for mutate in (
            lambda value: value.update(draft=True),
            lambda value: value["assets"].pop(),
            lambda value: value["assets"][0].update(digest="sha256:" + "c" * 64),
        ):
            changed = copy.deepcopy(release)
            mutate(changed)
            with self.assertRaises(ValueError):
                publisher.require_linux_release(changed, VERSION)


class PublishTests(unittest.TestCase):
    def test_published_release_appends_windows_without_mutating_linux(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / publisher.expected_filename(VERSION)
            path.write_bytes(b"fixture installer")
            release = linux_release()
            original_assets = copy.deepcopy(release["assets"])
            calls = []

            def api(endpoint, payload=None):
                calls.append((endpoint, payload))
                if endpoint == publisher.linux.API:
                    return {"private": True, "full_name": publisher.linux.REPOSITORY}
                if "/git/commits/" in endpoint:
                    return {"sha": SOURCE, "tree": {"sha": TREE}}
                if "/releases?per_page=" in endpoint:
                    return [copy.deepcopy(release)]
                if endpoint.endswith("/assets?per_page=100"):
                    return copy.deepcopy(release["assets"])
                for item in release["assets"]:
                    item["download_count"] = item.get("download_count", 0) + 1
                if payload is not None:
                    self.assertEqual(set(payload), {"body"})
                    release.update(payload)
                return copy.deepcopy(release)

            def run(command):
                if command[:3] == ["gh", "release", "view"]:
                    if command[3] == release["tag_name"]:
                        raise publisher.subprocess.CalledProcessError(1, command, stderr="release not found")
                    self.assertEqual(command[3], release["tag_name"].replace("%", "%25"))
                    return json.dumps({"tagName": release["tag_name"],
                                       "apiUrl": f"https://api.github.com/{publisher.linux.API}/releases/7"})
                self.assertEqual(command[:3], ["gh", "release", "upload"])
                self.assertEqual(command[3], release["tag_name"].replace("%", "%25"))
                self.assertNotIn("--clobber", command)
                uploaded = Path(command[4])
                asset = {
                    "id": len(release["assets"]) + 1, "name": uploaded.name,
                    "size": uploaded.stat().st_size, "state": "uploaded",
                    "digest": "sha256:" + publisher.linux.digest(uploaded),
                }
                release["assets"].append(asset)
                return ""

            with patch.object(publisher.linux, "api", side_effect=api), \
                 patch.object(publisher.linux, "run", side_effect=run), \
                 patch.object(publisher.linux, "git", return_value=directory), \
                 patch.object(publisher, "installer_metadata", return_value=manifest()):
                self.assertEqual(publisher.publish(path), release["html_url"])
                self.assertEqual([{key: value for key, value in item.items() if key != "download_count"}
                                  for item in release["assets"][:2]], original_assets)
                self.assertEqual(len(release["assets"]), 4)
                self.assertFalse(release["draft"])
                self.assertIn(publisher.SECTION_START, release["body"])
                self.assertIn("Windows ARM64 runtime and playback are untested", release["body"])
                # An identical retry neither duplicates assets nor patches existing notes.
                patches_before = sum(payload is not None for _, payload in calls)
                publisher.publish(path)
                self.assertEqual(len(release["assets"]), 4)
                self.assertEqual(sum(payload is not None for _, payload in calls), patches_before)

    def test_upload_refuses_a_cli_tag_resolving_to_another_release(self):
        with patch.object(publisher.linux, "api", return_value=linux_release()), \
             patch.object(publisher.linux, "run", return_value=json.dumps({
                 "tagName": publisher.linux.tag_for(VERSION),
                 "apiUrl": f"https://api.github.com/{publisher.linux.API}/releases/999",
             })) as run:
            with self.assertRaisesRegex(ValueError, "exact release"):
                publisher.linux.upload_asset(7, Path("test.zip"))
            self.assertTrue(all(call.args[0][:3] == ["gh", "release", "view"]
                                for call in run.call_args_list))

    def test_upload_uses_literal_tag_on_fixed_cli(self):
        release = linux_release()
        with patch.object(publisher.linux, "api", return_value=release), \
             patch.object(publisher.linux, "uploaded_asset", return_value={"id": 42}) as uploaded, \
             patch.object(publisher.linux, "run", side_effect=[json.dumps({
                 "tagName": release["tag_name"],
                 "apiUrl": f"https://api.github.com/{publisher.linux.API}/releases/7",
             }), ""]) as run:
            self.assertEqual(publisher.linux.upload_asset(7, Path("test.zip")), {"id": 42})
            self.assertEqual(run.call_args_list[-1].args[0][:4],
                             ["gh", "release", "upload", release["tag_name"]])
            uploaded.assert_called_once_with(7, "test.zip")

    def test_unpushed_or_different_source_tree_stops_before_upload(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / publisher.expected_filename(VERSION)
            path.write_bytes(b"fixture installer")
            with patch.object(publisher, "installer_metadata", return_value=manifest()), \
                 patch.object(publisher.linux, "run") as run, \
                 patch.object(publisher.linux, "api", side_effect=[
                     {"private": True, "full_name": publisher.linux.REPOSITORY},
                     {"sha": SOURCE, "tree": {"sha": "3" * 40}},
                 ]):
                with self.assertRaisesRegex(ValueError, "exact Windows build source"):
                    publisher.publish(path)
                run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
