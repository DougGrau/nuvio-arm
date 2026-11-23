# Nuvio ARM for Windows

This is the native Windows ARM64 port of the private Nuvio ARM project, based on
Nuvio Desktop 0.1.38-alpha. Windows and Ubuntu ARM64 downloads share the same
[private GitHub release](https://github.com/DougGrau/nuvio-arm/releases).
The Windows package contains an ARM64 Java runtime, native launcher, Skiko
renderer, mpv player, WebView2 bridge, QuickJS JNI library, Vulkan loader and the
full Nuvio streaming engine. The Windows player uses the Windows graphics and
WebView2 paths; Linux's Wayland/GTK integrations remain specific to Linux.

## Run on Windows

1. Use **Windows 11 ARM64**, such as a Snapdragon PC. Download the asset ending
   in `-windows-arm64.zip` and its `.sha256` file from the private release.
2. Extract the complete ZIP into a writable folder. Keep `Nuvio.exe`, `app/` and
   `runtime/` together, then open **Nuvio.exe**. No separate Java installation is
   needed. `Nuvio-debug.cmd` starts the same application with a visible console
   for diagnostics.
3. The player controls require the **Microsoft Edge WebView2 Evergreen Runtime
   for ARM64**, which is normally present on Windows 11. If it is missing,
   install it from [Microsoft's WebView2 download page](https://developer.microsoft.com/en-us/microsoft-edge/webview2/#download).

This portable build is unsigned, so Windows may display a publisher/reputation
warning. Compare the archive's SHA-256 with the release checksum before opening
it. In PowerShell, run `Get-FileHash .\Nuvio-*-windows-arm64.zip -Algorithm SHA256`.

Settings and account data use `%APPDATA%\Nuvio`; caches use
`%LOCALAPPDATA%\Nuvio\Cache`. They are outside the extracted application folder.
Existing Nuvio installations under the same Windows account may share those
settings. No account data or authenticated add-on URLs are included in the ZIP.

Updates are manual through this private repository. The upstream desktop
updater is disabled for this build. Close Nuvio, extract the next Windows ARM64
ZIP into a new folder, and launch its `Nuvio.exe`. The old application folder can
be retained for rollback; keep the user profile directories intact.

## Verification status

The package was compiled and checked on Linux: every packaged Windows executable
and selected ARM64 JNI DLL has an ARM64 PE header, native imports are checked,
and every payload file is recorded with its SHA-256 in
`windows-arm64-build.json`. `native-validation.json` records the native checks.
These checks **do not prove Windows startup, playback, WebView2 controls or HDR**.
The build manifest explicitly records static-only validation.

The optional `Windows ARM64 release smoke test` GitHub Actions workflow tests an
already published archive on a Windows ARM64 runner. It verifies the archive,
starts the bundled JVM, loads the native DLLs, checks the engine API and QuickJS
evaluation, decodes synthesized PCM audio through EOF with null outputs, opens
the real launcher with a fresh profile and captures a startup screenshot on the
temporary runner. Text results and failure diagnostics are retained in the job
log and summary; this standalone workflow does not retain the screenshot. A successful smoke run still does
not validate video playback, hardware decoding, fullscreen behavior or HDR on a
real display. Consult the release notes and any linked smoke result for the
specific archive; do not infer a runtime pass from the presence of the workflow.

## Build from source

Use a Linux x86_64 host with Git, Python 3.12+, JDK 17, the Gradle wrapper and the
`pefile` (`python3 -m pip install pefile`), 7-Zip 23+ (`7zz`, with ARM64 BCJ
support), and the standard native build tools listed in
[the native build guide](https://github.com/DougGrau/nuvio-arm/blob/main/arm64/windows/NATIVE-BUILD.md).
Build in an external directory; keep downloaded binaries and build caches out
of the source checkout. The pinned cross-toolchain and runtime download URLs and
hashes are in `native-dependencies.json` and `dependencies.json` beside this
file. Use paths without spaces or shell metacharacters for the native builds.

Compile the Windows application sources and select the matching Windows ARM64
Compose/Skiko runtime independently of the Linux build host:

```sh
JAVA_HOME=/path/to/jdk17 bash ./gradlew \
  -Pnuvio.desktop.target=windows-arm64 :composeApp:stageWindowsArm64App
```

The staged JARs are written to `composeApp/build/windows-arm64/app`. The existing
public release client configuration JAR is reused; personal profiles and tokens
are not build inputs. Gradle may also need the Android SDK configured as
specified by the repository's existing build setup.

Prepare the engine, player bridge, QuickJS and Vulkan loader as described in the
native build guide. The package builder expects these inputs:

| Location below the build directory | Required contents |
| --- | --- |
| `bridge/` | `player_bridge.dll`, `WebView2Loader.dll`, `player-bridge-build.json`, licenses |
| `native/` | `nuvio_engine.dll`, `libquickjs.dll`, `vulkan-1.dll`, `vulkan-loader-build.json`, licenses |
| `licenses/` | Additional native dependency licenses |
| `src/nuvio-engine/` | Pinned engine checkout and its generated package/license files |

The Vulkan loader has a dedicated cross-build helper:

```sh
python3 arm64/windows/build-vulkan-loader.py \
  --toolchain /path/to/tools/llvm-mingw-20260407 \
  --cmake /path/to/tools/cmake-3.31.12/bin/cmake \
  --work-dir /path/to/build/vulkan --output-dir /path/to/build/native
```

Commit all source changes before packaging. `package.py` refuses a dirty source
checkout so the embedded source commit/tree identify a reviewable build. It
downloads and checks the pinned ARM64 JRE and mpv package, builds the native
Rose Gold launcher, assembles the application, verifies native dependencies and
writes the ZIP plus checksum without publishing:

```sh
python3 arm64/windows/package.py \
  --version '0.1.38~alpha+local1' \
  --build-root /path/to/build \
  --toolchain /path/to/tools/llvm-mingw-20260407 \
  --sevenzip /path/to/7zz \
  --output-dir /path/to/output
```

Pass `--app-jars /path/to/app` to use a different staged JAR directory. The ZIP
name normalizes Debian's `~` to `-`, for example
`Nuvio-0.1.38-alpha+local1-windows-arm64.zip`. Native source pins reproduce the
implementation; build timestamps mean separately rebuilt archives need not be
byte-identical.

## Publish alongside Linux

Publish the matching Linux ARM64 installer first using the existing Debian
release process. Push the Windows source commit, then run this command from a
Linux checkout authenticated to the private repository with GitHub CLI:

```sh
python3 arm64/publish_windows_release.py \
  /path/to/output/Nuvio-0.1.38-alpha+local1-windows-arm64.zip
```

The companion publisher checks the Windows manifest and pushed source tree,
verifies the existing Linux asset/version/hash, uploads the Windows ZIP and
checksum using the release ID, and verifies the remote hashes before appending
Windows release notes. It preserves the original Linux tag, notes and installer.
The Windows source commit is recorded separately because the port was added
after the Linux release. Identical retries reuse the verified assets; conflicting
same-name bytes stop rather than replacing a published download. Application
changes require a new version and a matching Linux release.

The manual `Build, test and publish Windows ARM64` workflow performs the entire
cross-build on Linux, tests the resulting archive on `windows-11-arm`, and only
then uploads that exact archive alongside the existing Linux release. Only its
publication job has `contents: write`; build and test jobs have read-only access.
Use its `version` input to select the already-published Linux release. Build
artifacts and Windows diagnostic evidence are retained on the workflow run.
The checkout must include the committed build scripts; no upstream release is
created or modified. The repository's Actions setting must be enabled and permit
the referenced `actions/*` helpers to run this full build workflow.

The optional smoke workflow accepts the Windows ZIP's numeric release asset ID,
exact version and SHA-256. It is manual, has read-only repository permissions,
and does not publish or edit releases. It uses only native PowerShell steps and
this repository's test sources, so it works with the `local_only` Actions policy.
It requires Actions to be enabled and an available `windows-11-arm` runner; the
inherited upstream publishing workflows are not needed for this process.

## Licenses and source

The ZIP retains Nuvio's license, native dependency notices under `licenses/`, and
Java's legal notices under `runtime/legal/`. Dependency provenance is recorded in
`dependencies.json`, `native-dependencies.json`, `player-bridge-build.json` and
`vulkan-loader-build.json`; the build manifest identifies this fork's exact
source commit. Source repositories include
[Nuvio Desktop](https://github.com/NuvioMedia/NuvioDesktop),
[Nuvio Engine](https://github.com/NuvioMedia/nuvio-engine),
[QuickJS JNI](https://github.com/dokar3/quickjs-kt),
[the mpv Windows builder](https://github.com/zhongfly/mpv-winbuild),
[Skiko](https://github.com/JetBrains/skiko),
[JNA](https://github.com/java-native-access/jna),
[Temurin](https://github.com/adoptium/temurin21-binaries), and
[the Khronos Vulkan loader](https://github.com/KhronosGroup/Vulkan-Loader).
Use the recorded versions and commits when obtaining the corresponding source.
