#!/usr/bin/env python3
"""Cross-build Nuvio's Windows ARM64 JNI player with LLVM-MinGW on Linux.

The C++ runtime is statically linked. WebView2Loader.dll is the only non-system
import; the Windows 11 WebView2 Evergreen Runtime supplies the browser itself.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import struct
import subprocess
import urllib.request
import uuid
import zipfile
from pathlib import Path


WEBVIEW_VERSION = "1.0.4370.26"
WEBVIEW_URL = (
    "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/"
    f"{WEBVIEW_VERSION}/microsoft.web.webview2.{WEBVIEW_VERSION}.nupkg"
)
WEBVIEW_SHA256 = "1c0dacac84b70109b3fd42f90c53a0ba942abc3a87590d7a4e0ccd86e4a06cf4"
JNI_URL = (
    "https://raw.githubusercontent.com/openjdk/jdk17u/jdk-17.0.17%2B10/"
    "src/java.base/windows/native/include/jni_md.h"
)
JNI_SHA256 = "dbf96659c4c840b15ef40237db0c65657eca7a70904225fc984deb38999df515"
ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "composeApp/src/desktopMain/native/windows/player_bridge.cpp"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def download(url: str, expected: str, path: Path) -> None:
    if path.exists() and digest(path) == expected:
        return
    temporary = path.with_suffix(path.suffix + ".download")
    with urllib.request.urlopen(url) as response, temporary.open("wb") as output:
        shutil.copyfileobj(response, output)
    if digest(temporary) != expected:
        temporary.unlink()
        raise RuntimeError(f"SHA-256 mismatch downloading {url}")
    temporary.replace(path)


def verify_arm64(path: Path) -> None:
    data = path.read_bytes()
    if len(data) < 64 or data[:2] != b"MZ":
        raise RuntimeError(f"Not a PE executable: {path}")
    offset = struct.unpack_from("<I", data, 0x3C)[0]
    if data[offset:offset + 4] != b"PE\0\0" or struct.unpack_from("<H", data, offset + 4)[0] != 0xAA64:
        raise RuntimeError(f"Not a native Windows ARM64 executable: {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, required=True, help="LLVM-MinGW installation directory")
    parser.add_argument("--jdk-include", type=Path, required=True, help="JDK include directory containing jni.h")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, required=True)
    args = parser.parse_args()
    toolchain = args.toolchain.resolve()
    output = args.output_dir.resolve()
    cache = args.cache_dir.resolve()
    compiler = toolchain / "bin/aarch64-w64-mingw32-clang++"
    reader = toolchain / "bin/llvm-readobj"
    for required in (compiler, reader, args.jdk_include / "jni.h"):
        if not required.is_file():
            parser.error(f"Missing input: {required}")
    output.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    package = cache / f"webview2-{WEBVIEW_VERSION}.nupkg"
    download(WEBVIEW_URL, WEBVIEW_SHA256, package)
    sdk = cache / f"webview2-{WEBVIEW_VERSION}"
    # Always unpack the verified archive so a modified cache cannot supply headers
    # or a loader unrelated to the recorded SDK digest.
    with zipfile.ZipFile(package) as archive:
        archive.extractall(sdk)
    compat = cache / "webview2-compat"
    compat.mkdir(exist_ok=True)
    (compat / "EventToken.h").write_text("#include <eventtoken.h>\n")
    win_headers = cache / "jni-win32"
    win_headers.mkdir(exist_ok=True)
    download(JNI_URL, JNI_SHA256, win_headers / "jni_md.h")

    # Microsoft's generated header uses MIDL_INTERFACE UUID attributes, while
    # MinGW's __uuidof uses template declarations. Derive the declarations from
    # the pinned SDK header rather than maintaining a second list of GUIDs.
    header = sdk / "build/native/include/WebView2.h"
    declarations = ["#pragma once", "#include <WebView2.h>"]
    interfaces = re.findall(r'MIDL_INTERFACE\("([0-9a-fA-F-]+)"\)\s+(\w+)\s*:', header.read_text())
    if not interfaces:
        raise RuntimeError("No WebView2 interface UUIDs found")
    for identifier, name in interfaces:
        value = uuid.UUID(identifier)
        fields = [*value.fields[:3], *value.bytes[8:]]
        declarations.append(f"__CRT_UUID_DECL({name},{','.join(hex(field) for field in fields)})")
    uuid_header = compat / "webview2_uuid.h"
    uuid_header.write_text("\n".join(declarations) + "\n")

    dll = output / "player_bridge.dll"
    command = [
        str(compiler), "-std=c++17", "-O2", "-shared", "-static",
        "-DUNICODE", "-D_UNICODE", "-DNOMINMAX", "-DWIN32_LEAN_AND_MEAN",
        "-I", str(compat), "-include", str(uuid_header),
        "-I", str(args.jdk_include.resolve()), "-I", str(win_headers),
        "-I", str(header.parent), str(SOURCE),
        str(sdk / "build/native/arm64/WebView2Loader.dll.lib"),
        "-lole32", "-luser32", "-lgdi32", "-ldwmapi", "-lshell32", "-ld3d11", "-luuid",
        "-Wl,--no-insert-timestamp", "-Wl,--strip-debug", "-o", str(dll),
    ]
    subprocess.run(command, check=True)
    loader = output / "WebView2Loader.dll"
    shutil.copy2(sdk / "build/native/arm64/WebView2Loader.dll", loader)
    verify_arm64(dll)
    verify_arm64(loader)
    exports = subprocess.check_output([str(reader), "--coff-exports", str(dll)], text=True)
    expected = set(re.findall(r"\b(Java_com_nuvio_\w+)\s*\(", SOURCE.read_text()))
    actual = set(re.findall(r"Name: (Java_com_nuvio_\w+)", exports))
    if expected != actual:
        raise RuntimeError(f"JNI export mismatch: missing={expected - actual}, extra={actual - expected}")
    imports = subprocess.check_output([str(reader), "--coff-imports", str(dll)], text=True)
    import_names = re.findall(r"Name: (\S+)", imports)
    if any("libc++" in name.lower() or "libwinpthread" in name.lower() for name in import_names):
        raise RuntimeError("The bridge unexpectedly requires an external C++ runtime")
    licenses = output / "licenses"
    licenses.mkdir(exist_ok=True)
    for name in ("LICENSE.txt", "NOTICE.txt"):
        shutil.copy2(sdk / name, licenses / f"WebView2-{name}")
    shutil.copy2(toolchain / "LICENSE.TXT", licenses / "LLVM-MinGW-LICENSE.TXT")
    report = {
        "architecture": "arm64", "webview2_version": WEBVIEW_VERSION,
        "webview2_package_url": WEBVIEW_URL, "webview2_package_sha256": WEBVIEW_SHA256,
        "jni_windows_header_url": JNI_URL, "jni_windows_header_sha256": JNI_SHA256,
        "jni_header_sha256": digest(args.jdk_include / "jni.h"),
        "compiler": subprocess.check_output([str(compiler), "--version"], text=True).splitlines()[0],
        "source_sha256": digest(SOURCE),
        "callback_header_sha256": digest(SOURCE.with_name("mingw_callback.h")),
        "jni_exports": sorted(expected), "imports": import_names,
        "files": {path.name: digest(path) for path in (dll, loader)},
    }
    (output / "player-bridge-build.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Built {dll}; verified ARM64 loader and {len(expected)} JNI exports")


if __name__ == "__main__":
    main()
