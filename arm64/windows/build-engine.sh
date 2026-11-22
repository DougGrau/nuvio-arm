#!/usr/bin/env bash
# Cross-build the full 0.1.6 engine (libtorrent + OpenSSL), without Docker.
set -euo pipefail
if [[ $# != 2 ]]; then
    echo "usage: $0 BUILD_DIRECTORY LLVM_MINGW_ROOT" >&2
    exit 2
fi
build_root=$(mkdir -p "$1" && cd "$1" && pwd)
llvm_root=$(cd "$2" && pwd)
engine_root="$build_root/src/nuvio-engine"
engine_commit=167f8541d2e07212a9cf7034b9ca4a0c3b6be4d3
if [[ ! -d "$engine_root/.git" ]]; then
    git clone https://github.com/NuvioMedia/nuvio-engine.git "$engine_root"
    git -C "$engine_root" checkout --detach "$engine_commit"
fi
[[ $(git -C "$engine_root" rev-parse HEAD) == "$engine_commit" ]] || {
    echo 'Engine source does not match the pinned commit' >&2; exit 1;
}
# Upstream already builds Windows ARM64 with llvm-mingw. Its container scripts
# hard-code /source and /opt/llvm-mingw; relocate only those paths. Preserve its
# dependency checksums, streaming patches, TLS/system trust, ABI and verifier.
python3 - "$engine_root" "$llvm_root" <<'PY'
import pathlib, re, subprocess, sys
root, llvm = map(pathlib.Path, sys.argv[1:])
for path in (root, llvm):
    if not re.fullmatch(r"[A-Za-z0-9_./+-]+", str(path)):
        raise SystemExit("Use build/tool paths without spaces or shell metacharacters")
paths = [
    'scripts/build-windows-openssl.sh',
    'scripts/build-windows-package-in-container.sh',
    'scripts/verify-windows-package-in-container.sh',
    'cmake/windows-llvm-mingw-toolchain.cmake',
]
changed = set(subprocess.check_output(['git', '-C', str(root), 'diff', '--name-only', 'HEAD']).decode().splitlines())
untracked = subprocess.check_output(['git', '-C', str(root), 'ls-files', '--others', '--exclude-standard']).decode().splitlines()
if changed - set(paths) or untracked:
    raise SystemExit(f'Refusing modified/untracked engine source: {sorted(changed - set(paths)) + untracked}')
for name in paths:
    original = subprocess.check_output(['git', '-C', str(root), 'show', f'HEAD:{name}']).decode()
    adapted = original.replace('/opt/llvm-mingw', str(llvm))
    adapted = re.sub(r'(?<![\w/])/source(?![\w-])', str(root), adapted)
    adapted = adapted.replace('Builder base: ubuntu:22.04@sha256:0e0a0fc6d18feda9db1590da249ac93e8d5abfea8f4c3c0c849ce512b5ef8982',
                              'Builder: Linux host cross-build; pinned llvm-mingw 20260407')
    path = root / name
    if path.read_text() not in (original, adapted):
        raise SystemExit(f'Refusing to replace unexpected source changes: {path}')
    path.write_text(adapted)
PY
bash "$engine_root/scripts/build-windows-package-in-container.sh" aarch64
mkdir -p "$build_root/native"
cp "$engine_root/platform/windows/build/aarch64/package/nuvio-engine-windows-aarch64/bin/nuvio_engine.dll" "$build_root/native/"
cp "$engine_root/platform/windows/dist/nuvio-engine-windows-aarch64.zip" "$build_root/"
mkdir -p "$build_root/licenses/engine"
cp -R "$engine_root/platform/windows/build/aarch64/package/nuvio-engine-windows-aarch64/licenses/." "$build_root/licenses/engine/"
cp "$engine_root/platform/windows/build/aarch64/package/nuvio-engine-windows-aarch64/BUILD-INFO.txt" "$build_root/licenses/engine/BUILD-INFO.txt"
echo "Full ARM64 engine: $build_root/native/nuvio_engine.dll"
