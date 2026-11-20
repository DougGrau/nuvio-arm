# Nuvio ARM

Private ARM64 Linux fork of Nuvio Desktop (Kotlin/Compose Desktop + a C++/JNI libmpv player) for a Yoga Slim 7x on Ubuntu, GNOME/Wayland, 3680×2300 at 200%. `origin` is `DougGrau/nuvio-arm` (private, `main`); `upstream` is `NuvioMedia/NuvioDesktop`. Read `arm64/README.md` and `arm64/build-support/README.md` before build or release work.

## Workspace layout

`WS` = `/home/pugs/Documents/Codex/2026-11-14/o`. Only this repository (`WS/work/official`) is in git; everything else is laptop-only.

| Path | What it is |
| --- | --- |
| `WS/outputs/` | Built `.deb` installers and checksums; the Codex handoff document |
| `WS/work/toolchain/jdk17` | Build JDK (there is no system `java`) |
| `WS/work/native-deps/prefix/usr` | Headers and libraries for libmpv, GTK 3 and WebKitGTK 4.1 (not installed system-wide) |
| `WS/work/gradle-cache` | Kotlin 2.4.10 compiler and Compose plugin JARs used for direct compiles |
| `WS/work/hdr/` | Codex's per-fix staging, release and GUI test folders. Treat as historical evidence: read, do not overwrite |
| `WS/work/claude/` | Claude's own helpers: `ktc.py` (Kotlin compile) and `gui/run.sh` (isolated GUI runs) |
| `~/.local/opt/nuvio-desktop-arm64/0.1.36-alpha` | The installed app image the user actually runs, with `../rollback/` copies |

## How changes are built

There is no working full Gradle build of the shipped image. The image is the upstream release plus patched Compose/Skiko JARs, JetBrains Runtime 25 and locally built native libraries, so changes are compiled individually and patched into a staged copy of the installed image.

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

## Staging, verifying and releasing

1. Copy the installed image to a new staging folder and apply only the changed files. `WS/work/hdr/global-fullscreen/release.py` (local13) is the latest worked example; it builds on `WS/work/hdr/main-lab/install/release.py`, which holds the tree-signature, JAR-diff, `.deb` verification and atomic exchange/rollback logic. Each of those scripts hard-codes one version and baseline, so write a new one per release rather than rerunning an old one.
2. Verify the visible behaviour in the isolated GUI session (below) against the staged image.
3. Package with a new Debian version (`0.1.36~alpha+localN`; local13 is the latest).
4. Activate the image for the user only after Nuvio is closed, keeping a rollback copy.

**`python3 arm64/package_deb.py ready-image …` (and `WS/work/package/bundle.py deb-from-image`, which calls it) publishes a GitHub release automatically.** It also tags a snapshot of the working tree. Never run it, activate a new image, or restart the user's running Nuvio without the user's go-ahead.

## Isolated GUI checks

`WS/work/claude/gui/run.sh LABEL [IMAGE_DIR] < commands` starts a headless GNOME session with a private profile, a synthetic local add-on and no network, runs the app, and saves 3680×2300 screenshots plus `-preview.png` copies to `WS/work/claude/gui/qa/LABEL-*/`. It never touches the user's real profile or session.

```sh
printf 'wait 12\nkey 0xffeb\nwait 2\nshot home\nclose\n' | WS/work/claude/gui/run.sh smoke
```

Commands: `wait N`, `shot NAME`, `click X Y`, `move X Y`, `key 0xKEYSYM`, `keydown`/`keyup`, `waitpixel X Y MIN`, `waithealth`, `close`. Coordinates are logical pixels (1840×1150). A fresh session opens in the GNOME overview, so send Super (`0xffeb`) once after the app is up. The headless session cannot prove real HDR output; that needs the user's own display.

## Behaviour that must be preserved

- Window title **Nuvio ARM - By Pugs**, launcher name **Nuvio**, Rose Gold icon.
- The user's library, add-ons, watched state, continue-watching and playback positions. Never commit, publish or paste account tokens, add-on credentials, authenticated stream URLs or profile files (the test fixture under `WS/work/hdr` contains profile files too).
- Playback and its controls stay inside the main window, with native HDR, the GPU Home renderer, cursor hiding, chapters and screen-sleep inhibition intact.
- The playback HUD runs on its own private display, separate from the main window's GTK scaling. Do not force `GDK_SCALE=1` globally.
- Control sizing uses the **default screen's DPI** to match WebKit's page zoom. Using the private HUD screen's DPI makes the controls too small.
- F toggles fullscreen on Home, details and playback. Typing `f` in a text field still types, and holding F toggles only once.
