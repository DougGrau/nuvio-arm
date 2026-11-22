#!/usr/bin/env python3
"""Build the ARM64 Vulkan loader required by libmpv, including its D3D11 path.

libmpv imports vulkan-1.dll before selecting a renderer. Shipping Khronos's loader
lets the DLL load on Windows ARM systems whose display driver does not install a
Vulkan runtime; it does not install or require a Vulkan GPU driver.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tarfile
import urllib.request


VERSION = "1.4.363"
SOURCES = {
    "Vulkan-Loader": (
        "fa218055ff4948b159f31d43f800c808a13d51df",
        "ae107edcf183b6fc9d6dbd4f8b78bd3e1c08dbc6168b86e55244e614acdfeb27",
    ),
    "Vulkan-Headers": (
        "7feeb71f59b8c1531ef5f7bb4b36e1aac46a0acb",
        "6f7263dc91708f2df370ef4f0ef13b27609f6cddc1165e4d7f717e6746d18fea",
    ),
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source(name: str, work: Path) -> tuple[Path, dict[str, str]]:
    commit, expected = SOURCES[name]
    url = f"https://codeload.github.com/KhronosGroup/{name}/tar.gz/{commit}"
    archive = work / f"{name}-{commit}.tar.gz"
    if not archive.is_file() or sha256(archive) != expected:
        temporary = archive.with_suffix(".download")
        with urllib.request.urlopen(url) as response, temporary.open("wb") as output:
            shutil.copyfileobj(response, output)
        if sha256(temporary) != expected:
            temporary.unlink()
            raise RuntimeError(f"SHA-256 mismatch: {url}")
        temporary.replace(archive)
    with tarfile.open(archive) as tar:
        tar.extractall(work, filter="data")
    return work / f"{name}-{commit}", {"commit": commit, "archive_sha256": expected, "url": url}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, required=True, help="LLVM-MinGW installation")
    parser.add_argument("--cmake", type=Path, required=True, help="CMake executable, version 3.26 or later")
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--mpv", type=Path, help="Optionally verify all of this libmpv DLL's Vulkan imports")
    args = parser.parse_args()
    work, output = args.work_dir.resolve(), args.output_dir.resolve()
    toolchain, cmake = args.toolchain.resolve(), args.cmake.resolve()
    compiler = toolchain / "bin/aarch64-w64-mingw32-clang"
    reader = toolchain / "bin/llvm-readobj"
    for required in (cmake, compiler, reader):
        if not required.is_file():
            parser.error(f"Missing input: {required}")
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    loader, loader_info = source("Vulkan-Loader", work)
    headers, headers_info = source("Vulkan-Headers", work)
    prefix = work / "headers-install"
    subprocess.run([
        str(cmake), "-S", str(headers), "-B", str(work / "headers-build"),
        f"-DCMAKE_INSTALL_PREFIX={prefix}", "-DVULKAN_HEADERS_ENABLE_TESTS=OFF",
    ], check=True)
    subprocess.run([str(cmake), "--install", str(work / "headers-build")], check=True)
    build = work / "loader-build"
    subprocess.run([
        str(cmake), "-S", str(loader), "-B", str(build),
        "-DCMAKE_SYSTEM_NAME=Windows", "-DCMAKE_SYSTEM_PROCESSOR=arm64",
        f"-DCMAKE_C_COMPILER={compiler}", f"-DCMAKE_ASM_COMPILER={compiler}",
        f"-DCMAKE_RC_COMPILER={toolchain / 'bin/aarch64-w64-mingw32-windres'}",
        "-DCMAKE_BUILD_TYPE=Release", f"-DCMAKE_PREFIX_PATH={prefix}",
        "-DBUILD_TESTS=OFF", "-DBUILD_WERROR=OFF", "-DUSE_GAS=ON",
        "-DCMAKE_SHARED_LINKER_FLAGS=-Wl,--no-insert-timestamp",
    ], check=True)
    subprocess.run([str(cmake), "--build", str(build), "--parallel", "4"], check=True)
    dll = output / "vulkan-1.dll"
    shutil.copy2(build / "loader/vulkan-1.dll", dll)
    data = dll.read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[:2] != b"MZ" or data[pe:pe + 4] != b"PE\0\0" or struct.unpack_from("<H", data, pe + 4)[0] != 0xAA64:
        raise RuntimeError("Vulkan loader is not an ARM64 PE executable")
    imports_text = subprocess.check_output([str(reader), "--coff-imports", str(dll)], text=True)
    imports = re.findall(r"Name: (\S+)", imports_text)
    allowed = {"cfgmgr32.dll", "kernel32.dll", "advapi32.dll"}
    unexpected = {name for name in imports if name.lower() not in allowed and not name.lower().startswith("api-ms-win-")}
    if unexpected:
        raise RuntimeError(f"Unexpected Vulkan loader imports: {unexpected}")
    exports_text = subprocess.check_output([str(reader), "--coff-exports", str(dll)], text=True)
    exports = set(re.findall(r"Name: (\w+)", exports_text))
    required = {"vkGetInstanceProcAddr", "vkGetDeviceProcAddr", "vkCreateInstance", "vkEnumeratePhysicalDevices"}
    mpv_info = None
    if args.mpv:
        mpv_imports = subprocess.check_output([str(reader), "--coff-imports", str(args.mpv)], text=True)
        block = next((block for block in mpv_imports.split("Import {") if "Name: vulkan-1.dll" in block), None)
        if block is None:
            raise RuntimeError("Provided libmpv has no Vulkan loader import")
        symbols = set(re.findall(r"Symbol: (\w+)", block.split("}")[0]))
        required.update(symbols)
        mpv_info = {"sha256": sha256(args.mpv), "verified_vulkan_imports": sorted(symbols)}
    if required - exports:
        raise RuntimeError(f"Vulkan loader misses exports: {required - exports}")
    licenses = output / "licenses/vulkan"
    licenses.mkdir(parents=True, exist_ok=True)
    for name, directory, license_file in (
        ("Vulkan-Loader", loader, "LICENSE.txt"), ("Vulkan-Headers", headers, "LICENSE.md"),
    ):
        destination = licenses / name
        destination.mkdir(exist_ok=True)
        shutil.copy2(directory / license_file, destination / license_file)
        shutil.copytree(directory / "LICENSES", destination / "LICENSES", dirs_exist_ok=True)
    report = {
        "version": VERSION, "architecture": "arm64", "sources": {
            "Vulkan-Loader": loader_info, "Vulkan-Headers": headers_info,
        },
        "compiler": subprocess.check_output([str(compiler), "--version"], text=True).splitlines()[0],
        "sha256": sha256(dll), "imports": imports, "export_count": len(exports),
        "mpv": mpv_info,
    }
    (output / "vulkan-loader-build.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Built {dll}; verified native ARM64, {len(exports)} exports and Windows-only imports")


if __name__ == "__main__":
    main()
