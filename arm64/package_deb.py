#!/usr/bin/env python3
"""Verify, package and publish a prepared Nuvio ARM64 application image."""
import argparse
import fcntl
import hashlib
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path


HERE = Path(__file__).resolve().parent
PACKAGE = 'nuvio-desktop-arm64'
PREFIX = Path('/opt') / PACKAGE
DESKTOP_ID = PACKAGE + '.desktop'
ICON = 'app-icon-rose_gold-transparent.png'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def manifest(directory):
    """Include bytes, permissions and symlink destinations without following links."""
    result = {}
    for path in sorted(directory.rglob('*')):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            value = ('link', os.readlink(path))
        elif stat.S_ISDIR(info.st_mode):
            value = ('directory', '')
        elif stat.S_ISREG(info.st_mode):
            value = ('file', sha256(path))
        else:
            raise ValueError(f'Unsupported application entry {path}')
        result[path.relative_to(directory).as_posix()] = (stat.S_IMODE(info.st_mode), *value)
    return result


def desktop_entry(prefix=PREFIX):
    return f'''[Desktop Entry]
Type=Application
Name=Nuvio
Comment=Nuvio media player for Linux ARM64
Exec="{prefix}/bin/nuvio-iris" %u
Icon={prefix}/lib/{ICON}
Terminal=false
Categories=AudioVideo;Player;
StartupNotify=true
StartupWMClass=com-nuvio-app-MainKt
MimeType=x-scheme-handler/nuvio;
'''


def dependencies(wayland=True):
    upstream = (HERE / 'debian-depends.txt').read_text().strip()
    require(upstream and '\n' not in upstream, 'Expected one Debian dependency list')
    extra = ', libwayland-client0, libwayland-egl1, libegl1' if wayland else ''
    return upstream + extra + ', libgstreamer-plugins-base1.0-0'


def verify_archive(artifact, package_tree, version):
    """Read the actual Debian payload and compare every staged entry."""
    control = (package_tree / 'DEBIAN/control').read_text()
    expected_dependencies = next(line.removeprefix('Depends: ') for line in control.splitlines()
                                 if line.startswith('Depends: '))
    fields = (('Package', PACKAGE), ('Version', version), ('Architecture', 'arm64'),
              ('Depends', expected_dependencies))
    for field, value in fields:
        actual = subprocess.check_output(['dpkg-deb', '-f', artifact, field], text=True).strip()
        require(actual == value, f'Incorrect package {field}: {actual}')
    expected = {name: value for name, value in manifest(package_tree).items()
                if name != 'DEBIAN' and not name.startswith('DEBIAN/')}
    seen = {}
    with subprocess.Popen(['dpkg-deb', '--fsys-tarfile', artifact], stdout=subprocess.PIPE) as process:
        try:
            with tarfile.open(fileobj=process.stdout, mode='r|') as archive:
                for item in archive:
                    name = item.name.removeprefix('./').rstrip('/')
                    if name in ('', '.'):
                        continue
                    require(name not in seen, f'Duplicate Debian payload entry {name}')
                    require(item.uid == 0 and item.gid == 0, f'Incorrect owner for {name}')
                    if item.issym():
                        value = ('link', item.linkname)
                    elif item.isdir():
                        value = ('directory', '')
                    elif item.isfile():
                        with archive.extractfile(item) as source:
                            value = ('file', hashlib.file_digest(source, 'sha256').hexdigest())
                    else:
                        raise ValueError(f'Unsupported Debian payload entry {name}')
                    seen[name] = (stat.S_IMODE(item.mode), *value)
                    require(expected.get(name) == seen[name], f'Debian payload differs at {name}')
        finally:
            process.stdout.close()
        require(process.wait() == 0, 'Could not read the complete Debian payload')
    require(seen == expected, 'The Debian archive is missing staged files')
    print(f'Verified {len(seen)} package entries, including the desktop launcher', flush=True)


def publish(artifact):
    command = [sys.executable, str(HERE / 'publish_release.py'), str(artifact)]
    result = subprocess.run(command)
    if result.returncode:
        print(f'Package retained at {artifact}\nRetry publication with\n{shlex.join(command)}', file=sys.stderr)
        raise SystemExit(result.returncode)


def package_image(image, version, output_directory):
    image = image.resolve(strict=True)
    require(image.is_dir(), 'Expected a prepared application directory')
    require((image / 'bin/nuvio-iris').is_file(), 'Application launcher bin/nuvio-iris is missing')
    require((image / 'lib' / ICON).is_file(), f'Application icon lib/{ICON} is missing')
    require(not any(character in version for character in ('/', '\n', '\r', '\0')),
            'Invalid Debian package version')
    subprocess.run(['dpkg', '--validate-version', version], check=True)
    output_directory = output_directory.resolve()
    output_directory.mkdir(parents=True, exist_ok=True)
    artifact = output_directory / f'{PACKAGE}_{version}_arm64.deb'
    with (output_directory / '.nuvio-package.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with tempfile.TemporaryDirectory(prefix='.nuvio-build-', dir=output_directory) as directory:
            scratch = Path(directory)
            tree = scratch / 'package'
            application = tree / PREFIX.relative_to('/')
            expected_image = manifest(image)
            shutil.copytree(image, application, symlinks=True)
            require(manifest(application) == expected_image, 'Application changed while staging the package')
            desktop = tree / 'usr/share/applications' / DESKTOP_ID
            desktop.parent.mkdir(parents=True)
            desktop.write_text(desktop_entry())
            subprocess.run(['desktop-file-validate', desktop], check=True)
            control = tree / 'DEBIAN/control'
            control.parent.mkdir()
            control.write_text(f'''Package: {PACKAGE}
Version: {version}
Section: video
Priority: optional
Architecture: arm64
Maintainer: Local build <local@localhost>
Depends: {dependencies()}
Description: Local ARM64 build of Nuvio Desktop for Ubuntu
 Uses Nuvio Media's desktop application and native Linux ARM64 libraries.
''')
            if artifact.exists():
                try:
                    verify_archive(artifact, tree, version)
                except (OSError, ValueError, tarfile.TarError, subprocess.CalledProcessError) as error:
                    raise ValueError(f'Existing package {artifact} differs from this image. '
                                     'Increment the Debian version. The existing file was preserved.') from error
                print(f'Reusing verified package {artifact}', flush=True)
            else:
                built = scratch / artifact.name
                subprocess.run(['dpkg-deb', '--root-owner-group', '-Zzstd', '-z5', '--build', tree, built], check=True)
                verify_archive(built, tree, version)
                with built.open('rb') as source:
                    os.fsync(source.fileno())
                built.replace(artifact)
                directory_fd = os.open(output_directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
        publish(artifact)
    return artifact


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('ready-image',))
    parser.add_argument('image', type=Path)
    parser.add_argument('version')
    parser.add_argument('--output-dir', type=Path, default=HERE.parent / 'outputs')
    args = parser.parse_args()
    try:
        package_image(args.image, args.version, args.output_dir)
    except (OSError, ValueError, tarfile.TarError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
