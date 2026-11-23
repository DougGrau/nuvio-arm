"""Build a per-user Windows installer from a staged Nuvio ARM64 application."""
import argparse
import re
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ICON = HERE.parents[1] / "composeApp/src/desktopMain/resources/icons/app-icon-rose_gold-transparent.ico"
SAFE_COMPONENT = re.compile(r"[A-Za-z0-9_+()., @=-]+")


def build_installer(image, output, version, makensis="makensis"):
    image, output = Path(image).resolve(), Path(output).resolve()
    if not re.fullmatch(r"[0-9][A-Za-z0-9.+~-]*", version):
        raise ValueError("Unsupported installer version")
    if output.exists():
        raise FileExistsError(output)
    for path in (image, output, ICON):
        if any(character in str(path) for character in '\\"$\r\n'):
            raise ValueError(f"Unsupported NSIS path: {path}")
    output.parent.mkdir(parents=True, exist_ok=True)
    files, directories = [], []
    for entry in sorted(image.rglob("*")):
        name = entry.relative_to(image)
        if (entry.is_symlink() or not all(SAFE_COMPONENT.fullmatch(part) for part in name.parts)
                or name.as_posix().casefold() == "uninstall.exe"):
            raise ValueError(f"Unsupported installer member: {name}")
        relative = "\\".join(name.parts)
        if entry.is_file():
            files.append(relative)
        elif entry.is_dir():
            directories.append(relative)
        else:
            raise ValueError(f"Unsupported installer member: {name}")
    with tempfile.TemporaryDirectory(prefix="nuvio-installer-", dir=output.parent) as directory:
        temporary = Path(directory)
        uninstall = temporary / "uninstall.nsh"
        uninstall.write_text(
            "".join(f'Delete "$INSTDIR\\{name}"\n' for name in files)
            + "".join(f'RMDir "$INSTDIR\\{name}"\n'
                      for name in sorted(directories, key=lambda item: item.count("\\"), reverse=True)),
            encoding="utf-8",
        )
        installer = temporary / output.name
        subprocess.run(
            [str(makensis), "-V2", f"-DIMAGE={image}", f"-DOUTPUT={installer}",
             f"-DICON={ICON}", f"-DRELEASE_VERSION={version}", f"-DUNINSTALL_FILES={uninstall}",
             str(HERE / "installer.nsi")],
            check=True,
        )
        installer.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("version")
    parser.add_argument("--makensis", default="makensis")
    args = parser.parse_args()
    build_installer(args.image, args.output, args.version, args.makensis)
