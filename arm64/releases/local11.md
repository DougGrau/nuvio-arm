# Nuvio ARM 0.1.36~alpha+local11

Fixes the clipped window title and minimize, maximize and close buttons after
opening video playback on a scaled Wayland desktop.

The player previously set GTK's default X11 display to scale 1 for its offscreen
controls. JBR also uses that display to draw the main Wayland window's title
bar. Its decoration height changed after layout, leaving the app content over
the bottom of the title and buttons. On the reported laptop, the inset changed
from 37 to 61 logical pixels while the content remained at y=37.

Inline controls now use a separate GTK display connection. Both newly created
and warmed controls select its screen before realization. The main window's
GTK display keeps its desktop scale. Existing per-view DPI correction, native
HDR output, GPU Home renderer and pointer forwarding remain in place.

Only the embedded and standalone copies of `libplayer_bridge.so` change in
the prepared application image. Build it using
`arm64/build-support/ui-scale/build-bridge.sh` and replace both copies as
described in the build-support README.

Validation used an isolated GNOME Wayland session at 3680x2300, 200% scale,
with a synthetic HDR stream and a separate user profile. Two playback opens,
the Picture menu, title-bar repaint and returning Home kept the title and
buttons visible. Both the AWT top inset and content offset stayed at 37 logical
pixels. A GTK probe confirmed that the title bar retained scale 2 while the
controls used scale 1 on their separate display. The test stream reported
PQ/BT.2020 10-bit output with zero decoder drops.
