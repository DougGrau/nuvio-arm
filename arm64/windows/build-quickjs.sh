#!/usr/bin/env bash
# Build the JNI implementation used by quickjs-kt 1.0.15 for Windows ARM64.
set -euo pipefail
if [[ $# != 3 ]]; then
    echo "usage: $0 BUILD_DIRECTORY LLVM_MINGW_ROOT WINDOWS_JNI_INCLUDE_DIR" >&2
    exit 2
fi
build_root=$(mkdir -p "$1" && cd "$1" && pwd)
llvm_root=$(cd "$2" && pwd)
jni_include=$(cd "$3" && pwd)
source_root="$build_root/src/quickjs-kt"
commit=a081755bcdb18ee6afa7ffee25b8fa976f06d31f
if [[ ! -d "$source_root/.git" ]]; then
    git clone --branch v1.0.15 --depth 1 --recurse-submodules --shallow-submodules \
        https://github.com/dokar3/quickjs-kt.git "$source_root"
fi
[[ $(git -C "$source_root" rev-parse HEAD) == "$commit" ]] || {
    echo 'QuickJS source does not match the pinned commit' >&2; exit 1;
}
[[ $(git -C "$source_root/quickjs/native/quickjs" rev-parse HEAD) == 04be246001599f5995fa2f2d8c91a0f198d3f34c ]]
[[ $(git -C "$source_root/quickjs/native/c-vector" rev-parse HEAD) == 774773d4cb1e66dd736e90e7f482d4f22af464c6 ]]
for checkout in "$source_root" "$source_root/quickjs/native/quickjs" "$source_root/quickjs/native/c-vector"; do
    if ! git -C "$checkout" diff --quiet HEAD -- || [[ -n $(git -C "$checkout" ls-files --others --exclude-standard) ]]; then
        echo "Refusing modified/untracked QuickJS source: $checkout" >&2; exit 1
    fi
done
[[ -f "$jni_include/jni.h" && -f "$jni_include/win32/jni_md.h" ]]
source_dir="$source_root/quickjs/native"
mkdir -p "$build_root/native" "$build_root/licenses/quickjs"
bridge_sources=()
while IFS= read -r -d '' relative; do
    if [[ "$relative" == *.c ]]; then
        bridge_sources+=("$source_root/$relative")
    fi
done < <(git -C "$source_root" ls-files -z -- quickjs/native/jni)
# llvm-mingw supplies its maintained ARM64 winpthreads implementation. Link it
# statically, so loading this JNI DLL does not require a separate pthread DLL.
"$llvm_root/bin/aarch64-w64-mingw32-clang" \
    -std=gnu99 -O2 -shared -static -mguard=cf \
    -D_GNU_SOURCE -DCONFIG_WIN32 -DCONFIG_BIGNUM \
    "-DCONFIG_VERSION=\"$(tr -d '\r\n' < "$source_dir/quickjs/VERSION")\"" \
    "-ffile-prefix-map=$source_root=/quickjs-kt" \
    -I"$jni_include" -I"$jni_include/win32" \
    -I"$source_dir/quickjs" -I"$source_dir/common" -I"$source_dir/c-vector" \
    -I"$source_dir/jni" -I"$source_dir/jni/mapping" \
    "$source_dir/quickjs/cutils.c" "$source_dir/quickjs/dtoa.c" \
    "$source_dir/quickjs/libregexp.c" "$source_dir/quickjs/libunicode.c" \
    "$source_dir/quickjs/quickjs.c" "$source_dir/common/quickjs_version.c" \
    "$source_dir/common/quickjs_interrupt.c" "${bridge_sources[@]}" \
    "$source_dir/quickjs.def" \
    -Wl,--dynamicbase,--nxcompat,--high-entropy-va,--no-insert-timestamp \
    -lpthread -lm -o "$build_root/native/libquickjs.dll"
"$llvm_root/bin/llvm-strip" --strip-unneeded "$build_root/native/libquickjs.dll"
"$llvm_root/bin/llvm-readobj" --file-headers --coff-imports --coff-exports \
    "$build_root/native/libquickjs.dll" > "$build_root/quickjs-pe-report.txt"
grep -q IMAGE_FILE_MACHINE_ARM64 "$build_root/quickjs-pe-report.txt"
for symbol in initGlobals newRuntime newContext evaluate releaseContext releaseRuntime; do
    grep -q "Name: Java_com_dokar_quickjs_QuickJs_$symbol" "$build_root/quickjs-pe-report.txt"
done
if grep -Eiq 'Name: (libwinpthread|libgcc|libstdc\+\+).*\.dll' "$build_root/quickjs-pe-report.txt"; then
    echo 'QuickJS has an unexpected external compiler runtime dependency' >&2; exit 1
fi
cp "$source_root/LICENSE.txt" "$build_root/licenses/quickjs/QUICKJS-KT-LICENSE.txt"
cp "$source_dir/quickjs/LICENSE" "$build_root/licenses/quickjs/QUICKJS-LICENSE.txt"
cp "$source_dir/c-vector/LICENSE" "$build_root/licenses/quickjs/C-VECTOR-LICENSE.txt"
cp "$llvm_root/LICENSE.TXT" "$build_root/licenses/quickjs/LLVM-MINGW-LICENSE.txt"
sha256sum "$build_root/native/libquickjs.dll"
echo "QuickJS JNI ARM64 resource: jni/windows_aarch64/libquickjs.dll"
