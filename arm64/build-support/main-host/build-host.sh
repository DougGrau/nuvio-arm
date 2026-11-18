#!/usr/bin/env bash
set -euo pipefail
here=$(dirname "$(realpath "$0")")
repo=$(realpath "$here/../../..")
image=$(realpath "${1:?Pass the original compatible ARM image}")
output=$(realpath -m "${2:?Pass a separate output directory}")
jdk=${NUVIO_BUILD_JDK:-${JAVA_HOME:-}}
if [[ ! -x "$jdk/bin/javac" ]]; then
    echo 'Set NUVIO_BUILD_JDK to the build JDK directory.' >&2
    exit 2
fi
mkdir -p "$output/tools" "$output/classes"
app="$image/lib/app"
export_asm=--add-exports=java.base/jdk.internal.org.objectweb.asm=ALL-UNNAMED
"$jdk/bin/javac" "$export_asm" -d "$output/tools" "$here"/*.java
"$jdk/bin/javac" --release 17 -cp "$app/*" -d "$output/classes" \
    "$repo/composeApp/src/desktopMain/java/com/nuvio/app/features/player/desktop/WaylandPlayerHost.java" \
    "$repo/composeApp/src/desktopMain/java/com/nuvio/app/features/player/desktop/PlayerPointer.java"
ui_jars=("$app"/ui-desktop-*.jar)
app_jars=("$app"/composeApp-desktop-*.jar)
[[ ${#ui_jars[@]} == 1 && -f "${ui_jars[0]}" && ${#app_jars[@]} == 1 && -f "${app_jars[0]}" ]]
for patch in RedirectHost RedirectWindow; do
    "$jdk/bin/java" "$export_asm" -cp "$output/tools:$app/*" "$patch" "${ui_jars[0]}" "$output/classes"
done
for patch in RenderOnlyMain RedirectLinuxResolver; do
    "$jdk/bin/java" "$export_asm" -cp "$output/tools:$app/*" "$patch" "${app_jars[0]}" "$output/classes"
done
printf '%s\n' "$output/classes"
