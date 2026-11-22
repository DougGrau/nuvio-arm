# Windows ARM64 native dependencies

These helpers cross-compile real ARM64 PE DLLs on Linux x86_64. They do not
provide a Windows emulator or replace a Windows startup/playback test.

`native-dependencies.json` pins the source commits and download hashes. Run the
tool bootstrap with Python 3.12 or newer; Git, Bash, Perl, Make, `curl`, `tar`,
`unzip` and the ordinary Linux file utilities must also be installed.

```sh
python3 arm64/windows/prepare-cross-tools.py /path/to/tools
export PATH=/path/to/tools/cmake-3.31.12/bin:/path/to/tools/ninja-1.13.2:$PATH
python3 arm64/windows/build-player-bridge.py \
  --toolchain /path/to/tools/llvm-mingw-20260407 \
  --jdk-include /path/to/jdk17/include \
  --output-dir /path/to/build/bridge --cache-dir /path/to/build/bridge-cache
mkdir -p /path/to/build/jni/win32
cp /path/to/jdk17/include/jni.h /path/to/build/jni/
cp /path/to/build/bridge-cache/jni-win32/jni_md.h /path/to/build/jni/win32/
bash arm64/windows/build-engine.sh /path/to/build /path/to/tools/llvm-mingw-20260407
bash arm64/windows/build-quickjs.sh /path/to/build /path/to/tools/llvm-mingw-20260407 /path/to/build/jni
python3 arm64/windows/build-vulkan-loader.py \
  --toolchain /path/to/tools/llvm-mingw-20260407 \
  --cmake /path/to/tools/cmake-3.31.12/bin/cmake \
  --work-dir /path/to/build/vulkan --output-dir /path/to/build/native
```

The JNI include directory must contain `jni.h` and `win32/jni_md.h` from a
matching OpenJDK release. After building the player bridge with `--jdk-include /path/to/jdk17/include`,
prepare that include layout using the bridge cache:

```sh
mkdir -p /path/to/build/jni/win32
cp /path/to/jdk17/include/jni.h /path/to/build/jni/
cp /path/to/bridge-cache/jni-win32/jni_md.h /path/to/build/jni/win32/
```

Pass `/path/to/build/jni` as the final `build-quickjs.sh` argument. Use build/tool
paths without shell metacharacters or spaces. The runtime packager's dependency
preparation also supplies the ARM64 Vulkan loader required by the selected mpv
build; see [Windows packaging](README.md).

The engine helper adapts the pinned upstream container scripts' two fixed paths
for a normal host build. It retains the libtorrent streaming patches, OpenSSL,
Windows certificate-store integration, static C/C++ runtime linking, licensing,
and the upstream ABI, PE architecture, imports and mitigation verifier. It
produces `native/nuvio_engine.dll` and the upstream native package archive with
its licenses. Build sources and caches remain below the supplied build path.

QuickJS uses the exact JNI sources matching `quickjs-kt-jvm` 1.0.15 and its
pinned QuickJS/c-vector submodules. It links llvm-mingw's ARM64 winpthreads
statically. It produces `native/libquickjs.dll`, `quickjs-pe-report.txt`, and
`licenses/quickjs/`. Package the DLL at `jni/windows_aarch64/libquickjs.dll` in an
application JAR, where the existing QuickJS library loader looks for it. The
script verifies ARM64 machine type, JNI entry points and absence of separate
compiler/pthread runtime dependencies.

Package all corresponding license files with the application. The source
archives/repositories linked in the pin manifest provide the exact source for
these native components. Runtime verification on Windows ARM64 remains required
for graphics, native playback, WebView2 controls, DRM-free local test media and
real-display HDR behavior.

The upstream engine embeds OpenSSL's build time and a PE linker timestamp, so
fresh engine builds are not byte-identical. The checked source/dependency pins
reproduce the implementation; each release records its built file's SHA-256.
