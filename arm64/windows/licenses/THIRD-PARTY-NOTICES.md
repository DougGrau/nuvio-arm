# Native Windows ARM64 distribution

Nuvio's original project license is included beside this notice. Java library
JARs retain their upstream metadata and notices. The bundled Temurin runtime
retains its complete `legal/` directory, LICENSE and NOTICE files.

* Temurin OpenJDK 21.0.12.1+1: https://github.com/adoptium/temurin21-binaries
  (GPLv2 with the Classpath Exception; see `runtime/legal/`).
* libmpv: zhongfly/mpv-winbuild ARM64 build `2026-11-22-c2a42f414f`, incorporating
  mpv `c2a42f414f`, FFmpeg and its configured codec dependencies. The GPLv2 text
  is included as `MPV-GPL-2.0.txt`. Exact upstream build recipes and source
  revision records: https://github.com/zhongfly/mpv-winbuild/tree/2026-11-22-c2a42f414f
  and https://github.com/mpv-player/mpv/tree/c2a42f414f .
* Nuvio engine 0.1.6, libtorrent, Boost, OpenSSL and try_signal: see `engine/`
  for their licenses and `native-dependencies.json` for pinned source revisions.
* QuickJS, quickjs-kt and c-vector: see `quickjs/` for licenses and
  `native-dependencies.json` for source revisions.
* Vulkan loader and headers: Khronos Vulkan 1.4.363, Apache-2.0/MIT notices in
  `vulkan/`; source archive hashes and revisions in `vulkan-loader-build.json`.
* Microsoft WebView2 Loader: bundled under the Microsoft WebView2 SDK license
  included here. Browser engine supplied separately by Microsoft's Evergreen
  WebView2 Runtime. SDK version and digest: `player-bridge-build.json`.
* LLVM-MinGW statically linked runtimes: LLVM/MinGW-w64 notices are retained
  with the QuickJS and engine license bundles.

This private build does not include account sessions, profile data, add-on
credentials, or developer signing credentials.
