#!/usr/bin/env python3
"""Fetch checksummed Linux x86_64 tools for the Windows ARM64 cross-build."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import tarfile
import tempfile
import urllib.request
import zipfile


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    if platform.system() != 'Linux' or platform.machine() not in ('x86_64', 'amd64'):
        parser.error('This pinned toolchain bundle is for a Linux x86_64 build host.')
    root = args.directory.resolve()
    downloads = root / 'downloads'
    downloads.mkdir(parents=True, exist_ok=True)
    pins = json.loads(Path(__file__).with_name('native-dependencies.json').read_text())
    installed = {}
    for tool in pins['linux_x86_64_tools']:
        archive = downloads / tool['url'].rsplit('/', 1)[1]
        if not archive.exists() or sha256(archive) != tool['sha256']:
            pending = archive.with_suffix(archive.suffix + '.download')
            with urllib.request.urlopen(tool['url']) as response, pending.open('wb') as stream:
                shutil.copyfileobj(response, stream)
            if sha256(pending) != tool['sha256']:
                pending.unlink()
                raise RuntimeError(f"Checksum mismatch: {tool['directory']}")
            pending.replace(archive)
        destination = root / tool['directory']
        marker = destination / '.archive-sha256'
        if not marker.exists() or marker.read_text().strip() != tool['sha256']:
            if destination.exists():
                raise RuntimeError(f'Refusing to replace an unverified existing tool: {destination}')
            with tempfile.TemporaryDirectory(dir=root) as temporary:
                staging = Path(temporary)
                if zipfile.is_zipfile(archive):
                    with zipfile.ZipFile(archive) as bundle:
                        bundle.extractall(staging)
                    source = staging
                else:
                    with tarfile.open(archive) as bundle:
                        bundle.extractall(staging, filter='data')
                    roots = list(staging.iterdir())
                    if len(roots) != 1 or not roots[0].is_dir():
                        raise RuntimeError('Unexpected toolchain archive layout')
                    source = roots[0]
                shutil.copytree(source, destination)
            executable = destination / tool['executable']
            executable.chmod(executable.stat().st_mode | 0o111)
            marker.write_text(tool['sha256'] + '\n')
        executable = destination / tool['executable']
        if not executable.is_file() or not os.access(executable, os.X_OK):
            raise RuntimeError(f'Missing tool executable: {executable}')
        installed[tool['directory']] = str(destination)
    print(json.dumps(installed, indent=2))


if __name__ == '__main__':
    main()
