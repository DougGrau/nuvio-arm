#!/bin/sh
# Snapdragon X video decoding preferences for the ARM desktop build.
if grep -qx 'qcom-iris-decoder' /sys/class/video4linux/video*/name 2>/dev/null; then
    if [ -z "${NUVIO_MPV_HWDEC:-}" ]; then
        export NUVIO_MPV_HWDEC=v4l2m2m-copy
        # Keep the validated software path for common HEVC streams in Auto.
        export NUVIO_MPV_SOFTWARE_HEVC_HD="${NUVIO_MPV_SOFTWARE_HEVC_HD:-1}"
    fi
    export NUVIO_PLAYBACK_HEALTH="${NUVIO_PLAYBACK_HEALTH:-1}"
fi
if [ -n "${WAYLAND_DISPLAY:-}" ] && [ "${NUVIO_X11_PLAYER:-0}" != 1 ]; then
    # The offscreen WebKitGTK controls need X11 before AWT initializes GTK.
    export GDK_BACKEND=x11
    export _JAVA_OPTIONS="${_JAVA_OPTIONS:+$_JAVA_OPTIONS }-Dawt.toolkit.name=WLToolkit"
    export JAVA_TOOL_OPTIONS="${JAVA_TOOL_OPTIONS:+$JAVA_TOOL_OPTIONS }-Dawt.toolkit.name=WLToolkit -Dcompose.swing.render.on.graphics=true -Dskiko.renderApi=OPENGL -Dsun.awt.disableMixing=true"
fi
exec "$(dirname "$0")/Nuvio" "$@"
