# Nuvio ARM

Private ARM64 fork of Nuvio Desktop (Kotlin/Compose Desktop + a C++/JNI libmpv player), with Ubuntu Linux and Windows 11 packages. The original Linux target is a Yoga Slim 7x on Ubuntu, GNOME/Wayland, 3680×2300 at 200%. `origin` is `DougGrau/nuvio-arm` (private, `main`); `upstream` is `NuvioMedia/NuvioDesktop`. Read `arm64/README.md` and `arm64/build-support/README.md` before Linux build or release work. For Windows ARM64, read `arm64/windows/README.md`: its Gradle target and portable packager are independent of the Linux image-patching procedure below.

## Workspace layout

`WS` = `/home/pugs/Documents/Codex/2026-11-14/o`. Only this repository (`WS/work/official`) is in git; everything else is laptop-only.

| Path | What it is |
| --- | --- |
| `WS/outputs/` | Built `.deb` installers and checksums; the Codex handoff document |
| `WS/work/toolchain/jdk17` | Build JDK (there is no system `java`) |
| `WS/work/native-deps/prefix/usr` | Headers and libraries for libmpv, GTK 3 and WebKitGTK 4.1 (not installed system-wide) |
| `WS/work/gradle-cache` | Kotlin 2.4.10 compiler and Compose plugin JARs used for direct compiles |
| `WS/work/hdr/` | Codex's per-fix staging, release and GUI test folders. Treat as historical evidence: read, do not overwrite |
| `WS/work/claude/` | Claude's own helpers: `ktc.py` (Kotlin compile), `gui/run.sh` and `gui/live.sh` (isolated GUI runs), `shaders/` (shader timing), `release/` (staging scripts), `npu/` (NPU benchmark kit) |
| `~/.local/opt/nuvio-desktop-arm64/0.1.36-alpha` | The installed app image the user actually runs, with `../rollback/` copies. The folder keeps this name whatever version it holds: the launcher and the release scripts point at it |

## How changes are built

The shipped application JAR is the **official release JAR with only the fork's members replaced**: about 125 classes, the two ARM native libraries and the three player-ui files. Everything else in the image (patched Compose/Skiko JARs, JetBrains Runtime 25, ARM natives under `lib/app/resources`) is carried over from the previous image. Small changes are compiled individually and patched into a staged copy of the installed image.

- **Native bridge** (`composeApp/src/desktopMain/native/linux/`): builds in about 5 s and is byte-reproducible against the installed copy.
  ```sh
  NUVIO_BUILD_JDK=WS/work/toolchain/jdk17 NUVIO_NATIVE_PREFIX=WS/work/native-deps/prefix/usr \
    bash arm64/build-support/ui-scale/build-bridge.sh /path/to/output
  ```
  `libplayer_bridge.so` lives in two places in an image and both must match: `native/linux/` inside the app JAR and `lib/app/resources/native/linux/`.
- **Kotlin** (`composeApp/src/desktopMain/kotlin`): compile only the changed files against the installed image's JARs.
  ```sh
  python3 WS/work/claude/ktc.py /path/to/classes-out path/to/Changed.kt [more.kt ...]
  ```
  Replace only the classes you meant to change in the app JAR. Untouched classes from the same file can differ from the installed ones in debug metadata while having identical bytecode; check with `javap -p -c` before assuming a real difference.
- **Player controls UI** (`composeApp/src/desktopMain/resources/player-ui/`): plain HTML/JS resources inside the app JAR.
- **Whole app JAR with Gradle** (works; about 1.5 minutes). It builds every class but targets JVM 17 while the official JAR targets 11, so it is used to derive the fork's delta, not shipped whole.
  ```sh
  GRADLE_USER_HOME=WS/work/gradle-cache JAVA_HOME=WS/work/toolchain/jdk17 ANDROID_HOME=WS/work/toolchain/android-sdk \
    ./gradlew :composeApp:desktopJar -x :composeApp:buildLinuxPlayerBridge -x :composeMediaPlayer:buildNativeLinux
  ```

## Updating to a new upstream release

Done for 0.1.36 → 0.1.38 on 2026-11-21; `WS/work/claude/release/0.1.38-local1/release.py` is the worked example and `WS/work/claude/update-0.1.38/` holds its inputs.

1. `git fetch upstream --tags`. The fork has no shared history with upstream, so merge with an explicit base: `git merge-tree --write-tree --merge-base=<old tag> HEAD <new tag>`, then `git read-tree -u -m HEAD <tree>` and resolve the listed conflicts. `player_bridge.cpp` needs the most care: keep the fork's Wayland HUD path (`pushOverlayPixels`, `drawWaylandOverlay`) and port upstream's changes into it.
2. Download the official x86_64 `.deb` (`gh release download <tag> --repo NuvioMedia/NuvioDesktop`), check it against `SHA256SUMS.txt`, and compare its `lib/app` with the previous official release. If any library other than `composeApp-desktop-*.jar` changed, the patched Compose/Skiko JARs and natives must be redone (see `arm64/build-support/README.md`); for 0.1.38 none had.
3. Refresh `composeApp/libs/release-client-config.jar` and its JSON from the new official JAR (`arm64/build-support/extract-release-config.py`) before building, because version constants are inlined at compile time.
4. Build the merged tree and a pristine checkout of the new tag (a `git worktree`, with the fork's `composeApp/build.gradle.kts` and config JAR copied in) with the Gradle command above. Members that differ between the two JARs are the fork's delta; the pristine build must have the same member names as the official JAR.
5. The release script applies that delta to the official JAR, swaps in the rebuilt bridge, carries the launcher configuration changes over to `Nuvio.cfg`, and verifies the result. Then test in the isolated session, including `NUVIO_X11_PLAYER=1` for the fallback player.

## Staging, verifying and releasing

1. Copy the installed image to a new staging folder and apply only the changed files. `WS/work/claude/release/local14/release.py` is the latest worked example (bridge plus player-ui files; the upscaling release, since withdrawn; `local15/release.py` beside it repackages an unchanged image), after Codex's `WS/work/hdr/global-fullscreen/release.py` (local13, Kotlin classes); it builds on `WS/work/hdr/main-lab/install/release.py`, which holds the tree-signature, JAR-diff, `.deb` verification and atomic exchange/rollback logic. Each of those scripts hard-codes one version and baseline, so write a new one per release rather than rerunning an old one.
2. Verify the visible behaviour in the isolated GUI session (below) against the staged image.
3. Package with a new Debian version (`<upstream version>~alpha+localN`; `0.1.36~alpha+local15` is the latest published).
4. Activate the image for the user only after Nuvio is closed, keeping a rollback copy.

**`python3 arm64/package_deb.py ready-image …` (and `WS/work/package/bundle.py deb-from-image`, which calls it) publishes a GitHub release automatically.** It also tags a snapshot of the working tree. Never run it, activate a new image, or restart the user's running Nuvio without the user's go-ahead.

## Isolated GUI checks

`WS/work/claude/gui/run.sh LABEL [IMAGE_DIR] < commands` starts a headless GNOME session with a private profile, a synthetic local add-on and no network, runs the app, and saves 3680×2300 screenshots plus `-preview.png` copies to `WS/work/claude/gui/qa/LABEL-*/`. It never touches the user's real profile or session.

```sh
printf 'wait 12\nkey 0xffeb\nwait 2\nshot home\nclose\n' | WS/work/claude/gui/run.sh smoke
```

Commands: `wait N`, `shot NAME`, `health NAME`, `click X Y`, `move X Y`, `key 0xKEYSYM`, `keydown`/`keyup`, `waitpixel X Y MIN`, `waithealth`, `close`. Coordinates are screenshot pixels (3680×2300), not logical ones. A fresh session opens in the GNOME overview, so send Super (`0xffeb`) once after the app is up, then `move 1500 700` so the pointer is off the sidebar. `health NAME` saves the player's health report (needs playback started; it refreshes every 10 s).

`WS/work/claude/gui/live.sh start LABEL [IMAGE_DIR]`, `live.sh do` and `live.sh stop` run the same session interactively: look at a screenshot, then send more commands. To reach playback: `waitpixel 400 1495 200`, `click 400 1495` (View Details), `waitpixel 600 1535 200`, `click 600 1535` (Play), `wait 2`, `click 2200 630` (stream), `waithealth`. `click 3364 236` opens the Picture panel; it closes itself when the pointer is idle, so keep moving the pointer during long waits. `QA_VIDEO=/path/clip.mkv` serves another test clip.

The headless session cannot prove real HDR output or real-display smoothness; those need the user's own display. Its frame-miss counts are pessimistic (a larger virtual screen, recorded continuously) and 1080p at 60 fps drops frames there even with no shader.

## Behaviour that must be preserved

- Window title **Nuvio ARM - By Pugs**, launcher name **Nuvio**, Rose Gold icon.
- The user's library, add-ons, watched state, continue-watching and playback positions. Never commit, publish or paste account tokens, add-on credentials, authenticated stream URLs or profile files (the test fixture under `WS/work/hdr` contains profile files too).
- Playback and its controls stay inside the main window, with native HDR, the GPU Home renderer, cursor hiding, chapters and screen-sleep inhibition intact.
- The playback HUD runs on its own private display, separate from the main window's GTK scaling. Do not force `GDK_SCALE=1` globally.
- Control sizing uses the **default screen's DPI** to match WebKit's page zoom. Using the private HUD screen's DPI makes the controls too small.
- F toggles fullscreen on Home, details and playback. Typing `f` in a text field still types, and holding F toggles only once.
- Do not add upscaling shaders back without the user asking. A Picture panel "AI upscaling" setting (FSRCNNX through mpv's `glsl-shaders`) shipped in local14 and was removed in local15 at the user's request because it did not work correctly on the real display. If it is ever revisited: the main player renders through mpv's OpenGL render API, where ArtCNN's compute shader aborted the player.
