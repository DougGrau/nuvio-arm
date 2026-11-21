#!/usr/bin/env bash
set -euo pipefail
here=$(dirname "$(realpath "$0")")
repo=$(realpath "$here/../../..")
output=$(realpath -m "${1:?Pass an output directory}")
jdk=${NUVIO_BUILD_JDK:-${JAVA_HOME:-}}
if [[ ! -f "$jdk/include/jni.h" ]]; then
    echo 'Set NUVIO_BUILD_JDK to the build JDK directory.' >&2
    exit 2
fi
native="$repo/composeApp/src/desktopMain/native/linux"
mkdir -p "$output"
cd "$output"
for protocol in color viewport fractional presentation; do
    cc -fPIC -c "$native/$protocol.c" -o "$protocol.o"
done
cc -c -I"$native" "$native/shaders.S" -o shaders.o
if [[ -n "${NUVIO_NATIVE_PREFIX:-}" ]]; then
    prefix=$(realpath "$NUVIO_NATIVE_PREFIX")
    read -ra cc_flags <<< "$(pkg-config --cflags glib-2.0 gdk-pixbuf-2.0 cairo pango libsoup-3.0)"
    read -ra link_flags <<< "$(pkg-config --libs glib-2.0 gio-2.0 gobject-2.0 cairo)"
    cc_flags+=(-I"$prefix/include" -I"$prefix/include/gtk-3.0" -I"$prefix/include/atk-1.0" -I"$prefix/include/webkitgtk-4.1")
    link_flags=(-L"$prefix/lib/aarch64-linux-gnu" -lmpv -l:libwebkit2gtk-4.1.so.0 -l:libjavascriptcoregtk-4.1.so.0 -l:libgtk-3.so.0 -l:libgdk-3.so.0 -lwayland-client -lwayland-egl -lEGL -lGL -lX11 -lXcomposite -lXext "${link_flags[@]}")
else
    packages=(mpv webkit2gtk-4.1 gtk+-3.0 x11 xcomposite xext wayland-client wayland-egl egl gl)
    read -ra cc_flags <<< "$(pkg-config --cflags "${packages[@]}")"
    read -ra link_flags <<< "$(pkg-config --libs "${packages[@]}")"
fi
c++ -std=c++17 -O2 -fPIC -shared -I"$jdk/include" -I"$jdk/include/linux" \
    "${cc_flags[@]}" "$native/player_bridge.cpp" "$native/video.cpp" \
    color.o viewport.o fractional.o presentation.o shaders.o -o libplayer_bridge.so.tmp \
    -Wl,-rpath,'$ORIGIN' -Wl,-z,defs "${link_flags[@]}" -lpthread
mv libplayer_bridge.so.tmp libplayer_bridge.so
printf '%s\n' "$output/libplayer_bridge.so"
