"""Extract the verified public release's client configuration class members."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import zipfile


def extract(source, destination):
    metadata = json.loads(Path(__file__).with_name('release-client-config.json').read_text())
    with source.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if digest != metadata['source_app_sha256']:
        raise ValueError('The input does not match the recorded upstream release JAR')
    if destination.exists():
        raise FileExistsError(f'Output already exists: {destination}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as upstream:
        entries = {name: upstream.read(name) for name in metadata['entries']}
    for name, data in entries.items():
        if hashlib.sha256(data).hexdigest() != metadata['entries'][name]:
            raise ValueError(f'Unexpected release class: {name}')
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in entries.items():
                archive.writestr(name, data)
        temporary.chmod(0o644)
        # Linking an output name fails atomically if another process created it.
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    print(f'Extracted {len(entries)} verified release configuration classes')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    extract(args.source.resolve(strict=True), args.destination.resolve())
