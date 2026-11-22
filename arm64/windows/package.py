#!/usr/bin/env python3
"""Package the compiled JVM application with verified native Windows ARM64 inputs.

This command builds the launcher and a portable ZIP; publication is a separate
explicit command. No application profile or host credentials are included.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

import pefile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PINS = json.loads((HERE / "dependencies.json").read_text())
SYSTEM_DLLS = set("""
advapi32 avicap32 avrt bcrypt bcryptprimitives cfgmgr32 comctl32 comdlg32 crypt32
d2d1 d3d11 d3d12 d3dcompiler_47 dbghelp dnsapi dsound dwrite dwmapi dxgi gdi32 imm32
iphlpapi kernel32 msimg32 mswsock ncrypt netapi32 normaliz ntdll ole32 oleaut32
opengl32 powrprof propsys psapi rasapi32 rpcrt4 secur32 setupapi shell32 shcore
shlwapi user32 userenv uxtheme version winhttp winmm winspool wintrust wldap32
ws2_32 wtsapi32 usp10 dxva2 msvcrt wininet hid winscard winspool.drv
""".split())


def run(*args, **kwargs):
    subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def digest(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def fetch(name, destination):
    pin = PINS[name]
    if not destination.exists() or digest(destination) != pin["sha256"]:
        with urllib.request.urlopen(pin["url"]) as source, destination.open("wb") as output:
            shutil.copyfileobj(source, output)
    if digest(destination) != pin["sha256"]:
        raise ValueError(f"{name} archive SHA-256 mismatch")


def pe_report(data, name):
    pe = pefile.PE(data=data)
    if pe.FILE_HEADER.Machine != 0xAA64:
        raise ValueError(f"Non-ARM64 Windows executable in package: {name}")
    imports = {item.dll.decode().lower() for attribute in
               ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT")
               for item in getattr(pe, attribute, [])}
    return {"machine": "ARM64", "imports": sorted(imports)}


def verify_native(image):
    reports = {}
    for path in image.rglob("*"):
        if path.suffix.lower() in (".exe", ".dll"):
            reports[str(path.relative_to(image))] = pe_report(path.read_bytes(), path.name)
    for path in (image / "app").glob("*.jar"):
        with zipfile.ZipFile(path) as jar:
            for name in jar.namelist():
                # Universal JNA/QuickJS jars also carry other platforms. Audit
                # only the exact Windows ARM64 entries selected by their loaders.
                if name.lower().endswith(".dll") and any(arch in name.lower() for arch in
                                                         ("arm64", "aarch64")):
                    reports[f"app/{path.name}!/{name}"] = pe_report(jar.read(name), name)
    names = {Path(name.split("!/")[-1]).name.lower() for name in reports}
    for name, report in reports.items():
        missing = [dll for dll in report["imports"]
                   if dll not in names and dll.removesuffix(".dll") not in SYSTEM_DLLS
                   and not dll.startswith(("api-ms-", "ext-ms-"))]
        if missing:
            raise ValueError(f"Unbundled native dependencies in {name}: {missing}")
    if not any("skiko" in name and "arm64" in name for name in reports):
        raise ValueError("Windows ARM64 Skiko runtime missing")
    if not any("win32-aarch64/jnidispatch.dll" in name for name in reports):
        raise ValueError("Windows ARM64 JNA runtime missing")
    return reports


def build_launcher(toolchain, output):
    icon = ROOT / "composeApp/src/desktopMain/resources/icons/app-icon-rose_gold-transparent.ico"
    resource = output.parent / "launcher.rc"
    resource.write_text(f'1 ICON "{icon.as_posix()}"\n1 24 "{(HERE / "launcher.manifest").as_posix()}"\n')
    obj = output.parent / "launcher-res.o"
    run(toolchain / "bin/aarch64-w64-mingw32-windres", resource, obj)
    run(toolchain / "bin/aarch64-w64-mingw32-clang++", "-std=c++17", "-O2", "-static",
        "-municode", "-mwindows", "-mguard=cf", HERE / "launcher.cpp", obj,
        "-Wl,--dynamicbase,--nxcompat,--high-entropy-va,--no-insert-timestamp",
        "-luser32", "-o", output)
    run(toolchain / "bin/llvm-strip", "--strip-unneeded", output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="Matching Linux Debian release version")
    parser.add_argument("--build-root", type=Path, required=True)
    parser.add_argument("--toolchain", type=Path, required=True)
    parser.add_argument("--sevenzip", type=Path, required=True)
    parser.add_argument("--app-jars", type=Path, default=ROOT / "composeApp/build/windows-arm64/app")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs")
    args = parser.parse_args()
    run("dpkg", "--validate-version", args.version)
    # Source provenance must describe a committed tree, not an invented snapshot.
    dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True)
    if dirty.strip():
        parser.error("Commit the Windows build sources before packaging")
    build = args.build_root.resolve()
    downloads = build / "downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    java_archive = downloads / "windows-jre.zip"
    mpv_archive = downloads / "mpv-arm64.7z"
    fetch("java", java_archive)
    fetch("mpv", mpv_archive)
    native_inputs = {
        "player_bridge.dll": build / "bridge/player_bridge.dll",
        "WebView2Loader.dll": build / "bridge/WebView2Loader.dll",
        "nuvio_engine.dll": build / "native/nuvio_engine.dll",
        "libquickjs.dll": build / "native/libquickjs.dll",
        "vulkan-1.dll": build / "native/vulkan-1.dll",
    }
    for path in native_inputs.values():
        if not path.is_file():
            parser.error(f"Build prerequisite missing: {path}")
    jars = sorted(args.app_jars.glob("*.jar"))
    if not any(path.name.startswith("composeApp-desktop") for path in jars):
        parser.error("Run :composeApp:stageWindowsArm64App first")
    with tempfile.TemporaryDirectory(prefix="nuvio-windows-package-", dir=build) as temporary:
        staging = Path(temporary)
        image = staging / "Nuvio"
        app = image / "app"
        native = app / "resources/native/windows"
        native.mkdir(parents=True)
        for path in jars:
            shutil.copy2(path, app / path.name)
        with zipfile.ZipFile(java_archive) as archive:
            archive.extractall(staging / "jre")
        runtime = next((staging / "jre").iterdir())
        shutil.move(runtime, image / "runtime")
        run(args.sevenzip.resolve(), "x", "-y", f"-o{staging / 'mpv'}", mpv_archive)
        native_inputs["libmpv-2.dll"] = staging / "mpv/libmpv-2.dll"
        for name, path in native_inputs.items():
            shutil.copy2(path, native / name)
        (native / "runtime-files.txt").write_text("\n".join(sorted(native_inputs)) + "\n")
        # The upstream QuickJS jar has no ARM64 Windows binary, but its loader
        # already requests exactly this resource path on an aarch64 Windows JVM.
        with zipfile.ZipFile(app / "nuvio-windows-arm64-natives.jar", "w", zipfile.ZIP_DEFLATED) as jar:
            jar.write(native / "libquickjs.dll", "jni/windows_aarch64/libquickjs.dll")
        build_launcher(args.toolchain.resolve(), image / "Nuvio.exe")
        (image / "Nuvio-debug.cmd").write_bytes((
            '@echo off\r\nsetlocal\r\ncd /d "%~dp0"\r\n'
            'set "PATH=%~dp0app\\resources\\native\\windows;%~dp0runtime\\bin;%PATH%"\r\n'
            '"%~dp0runtime\\bin\\java.exe" --enable-native-access=ALL-UNNAMED '
            '--add-opens=java.desktop/java.awt=ALL-UNNAMED '
            '--add-opens=java.desktop/java.awt.event=ALL-UNNAMED '
            '--add-opens=java.desktop/sun.awt.windows=ALL-UNNAMED '
            '-Dnuvio.updates.disabled=true "-Dcompose.application.home=%~dp0app" '
            '"-Dcompose.application.resources.dir=%~dp0app\\resources" '
            '"-Djava.library.path=%~dp0app\\resources\\native\\windows" '
            '-cp "%~dp0app\\*" com.nuvio.app.MainKt %*\r\npause\r\n'
        ).encode())
        shutil.copy2(HERE / "README.md", image / "README.md")
        licenses = image / "licenses"
        licenses.mkdir()
        for path in ROOT.glob("LICENSE*"):
            shutil.copy2(path, licenses / path.name)
        for source in (HERE / "licenses", build / "licenses", build / "bridge/licenses", build / "native/licenses"):
            if source.exists():
                shutil.copytree(source, licenses, dirs_exist_ok=True)
        engine_licenses = build / "src/nuvio-engine/platform/windows/build/aarch64/package/nuvio-engine-windows-aarch64"
        shutil.copytree(engine_licenses / "licenses", licenses / "engine", dirs_exist_ok=True)
        for path in engine_licenses.glob("*.txt"):
            shutil.copy2(path, licenses / ("engine-" + path.name))
        shutil.copy2(HERE / "dependencies.json", image / "dependencies.json")
        shutil.copy2(build / "bridge/player-bridge-build.json", image / "player-bridge-build.json")
        shutil.copy2(HERE / "native-dependencies.json", image / "native-dependencies.json")
        shutil.copy2(build / "native/vulkan-loader-build.json", image / "vulkan-loader-build.json")
        report = verify_native(image)
        (image / "native-validation.json").write_text(json.dumps(report, indent=2) + "\n")
        metadata = {
            "schema_version": 1, "version": args.version, "platform": "windows", "architecture": "arm64",
            "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            "source_tree": subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=ROOT, text=True).strip(),
            "verification": {"level": "static", "windows_arm64_runtime_tested": False},
            "files": {str(path.relative_to(image)): digest(path) for path in sorted(image.rglob("*")) if path.is_file()},
        }
        (image / "windows-arm64-build.json").write_text(json.dumps(metadata, indent=2) + "\n")
        filename = f"Nuvio-{args.version.replace('~', '-').replace(':', '-')}-windows-arm64.zip"
        archive_path = args.output_dir / filename
        if archive_path.exists():
            parser.error(f"Output already exists: {archive_path}; choose a separate output directory")
        with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for path in sorted(image.rglob("*")):
                if path.is_file():
                    archive.write(path, "Nuvio/" + str(path.relative_to(image)))
        checksum = digest(archive_path)
        archive_path.with_suffix(".zip.sha256").write_text(f"{checksum}  {filename}\n")
        print(f"Verified {len(report)} Windows ARM64 executables/libraries")
        print(f"Windows runtime/playback remain untested. Archive: {archive_path}\nSHA-256: {checksum}")


if __name__ == "__main__":
    main()
