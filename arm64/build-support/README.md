# ARM desktop build support

These sources produced the native Wayland player, GPU-rendered Home screen and
cursor fixes used by the ARM packages through `0.1.36~alpha+local10`. The main
application, current player bridge and generated Wayland protocol bindings live
under `composeApp/src` in this repository. `source-manifest.json` records the
original local helper files copied into this directory.

The packaged application combines an ARM application image, JetBrains Runtime
25 with `WLToolkit`, patched Compose and Skiko dependency JARs, and native Linux
libraries. Building the Gradle application alone still requires those image and
dependency preparation steps. Existing release `.deb` files provide the tested
runtime and prepared application image. Extract one into a separate directory
with `dpkg-deb -x PACKAGE.deb DESTINATION`; its image is under
`DESTINATION/opt/nuvio-desktop-arm64`.

The helpers below take explicit input and output paths. Their inputs must match
the dependency versions used by the application. Use a separate staging image
when applying generated classes or libraries.

## Required tools

Use Linux ARM64, Python 3.11 or newer, JDK 17, a C/C++ compiler, `pkg-config`, and
development packages for libmpv, GTK 3, WebKitGTK 4.1, GLib/GIO, Cairo, Pango,
GdkPixbuf, libsoup 3, X11/XComposite/Xext, Wayland, EGL and OpenGL. The installed
application runs on its bundled JetBrains Runtime. Set `NUVIO_BUILD_JDK` to the
JDK used to compile the helper classes.

## Native player

From the repository root, build the current bridge, including the local10
controls DPI correction, with the system development packages.

```sh
export NUVIO_BUILD_JDK=/path/to/jdk17
bash arm64/build-support/ui-scale/build-bridge.sh /path/to/native-output
```

For the original extracted dependency layout, set `NUVIO_NATIVE_PREFIX` to its
`usr` directory. The resulting `libplayer_bridge.so` belongs in both
`native/linux/libplayer_bridge.so` inside the application JAR and
`lib/app/resources/native/linux/libplayer_bridge.so` inside the prepared image.

## Home renderer

This helper requires an ARM source image with the original, unpatched Skiko JAR
and its matching application dependencies. It builds the native EGL renderer
and a patched Skiko JAR containing `HomeRenderer`.

```sh
python3 arm64/build-support/main-lab/home-gpu/rebuild.py \
  /path/to/original-arm-image /path/to/home-renderer-output
```

Copy the generated Skiko JAR into the staging image's `lib/app` directory and
the generated `libnuvio_home.so` into `lib/app/resources/native/linux`. The
current launcher source is `scripts/linux/nuvio-arm64-wayland.sh`.

## Compose and cursor integration

`main-host/build-host.sh` generates the dependency class changes from an
original compatible image. It also compiles the current Java host sources.

```sh
bash arm64/build-support/main-host/build-host.sh \
  /path/to/original-arm-image /path/to/host-classes
```

The generated `androidx` classes belong in the matching Compose UI JAR. The
generated `com/nuvio` classes belong in the application JAR. The checked-in
Kotlin source already expresses the corresponding application calls. The
bytecode patchers support preparing images from the original release JARs.

The cursor helper applies its two hooks to a compatible staged application JAR
and records the hashes of its seven output classes. It preserves the other JAR
entries.

```sh
bash arm64/build-support/main-lab/cursor/overlay.sh \
  /path/to/staged-arm-image /path/to/cursor-classes.json
```

## Public release client configuration

`composeApp/libs/release-client-config.jar` contains twelve platform-independent
client configuration classes extracted from Nuvio Desktop's public
`0.1.42-alpha` application JAR. Each class was verified byte-for-byte against
that release. The source archive digest, class digests and retained config JAR
digest are in `release-client-config.json`. These are the upstream application's
client settings. Account sessions, add-on credentials, libraries and watch
progress are stored separately in the application's user profile.

To reproduce the extracted members from that upstream JAR, run the following.
The regenerated ZIP container can have a different digest while its class
members remain identical.

```sh
python3 arm64/build-support/extract-release-config.py \
  /path/to/upstream/composeApp-desktop.jar /path/to/release-client-config.jar
```

The Linux image is based on `NuvioMedia/NuvioDesktop` release `0.1.42-alpha`
(`61ffbf9fe212bd64c37b58e6b60d891076bd3d21`). Rebuild the Wayland host hooks
against Compose `1.13.0` and the GPU Home renderer against Skiko `0.156.1`;
the matching `skiko-awt-runtime-linux-arm64` provides the native Skiko library.
Keep the ARM native member of the X11 fallback JAR and use Sherpa ONNX
`1.13.8`'s Linux AArch64 JAR, not the x64 native JAR from the public package.

The bundled Linux ARM64 engine uses `NuvioMedia/nuvio-engine` release `v0.1.7`
(`371c9fa4f57cd8f025f3fec69d609fb44fee41c6`), built with its Ubuntu 22.04
ARM64 container recipe and libtorrent `2.0.12`. The stripped ELF SHA-256 is
`37d6404d182f88f6ebde29b31162e209a6e0f4b2262ea00ef4742c8eaa536804`.
Place the same engine in the app JAR and image resource tree, and include
the package's third-party licenses beside the existing notices.
