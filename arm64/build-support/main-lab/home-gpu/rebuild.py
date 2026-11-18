"""Compile the Home renderer artifacts from a compatible unpatched ARM image."""
import argparse
from pathlib import Path

from build import build


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source_image', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    patched, library = build(args.source_image.resolve(strict=True), output)
    print(patched)
    print(library)
