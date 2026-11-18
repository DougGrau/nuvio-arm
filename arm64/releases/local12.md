# Nuvio ARM 0.1.36~alpha+local12

Corrects undersized playback buttons, text and menus on HiDPI displays while
retaining local11's title-bar clipping fix.

WebKitGTK derives its internal page scale from the default GTK screen's DPI.
The previous compensation incorrectly read the separate controls screen's DPI.
At 200% desktop scale these were 96 and 192 respectively, so the player page
was halved before being composited onto the display. The compensation now
reads the same default-screen DPI as WebKitGTK.

At 200% scale, the 44-pixel header buttons should occupy 88 physical pixels and
the 48-pixel transport buttons 96 physical pixels. The WebKit viewport matches
the host's logical dimensions, keeping the visible controls and pointer input
aligned. The separate GTK display, native HDR rendering, GPU Home renderer
and logical-resolution HUD painting remain in place.

Build the native bridge with `arm64/build-support/ui-scale/build-bridge.sh`
and replace its embedded and standalone copies in the staged application
image, as described in the build-support README.

Validation at 3680x2300 and 200% scale confirmed WebKit zoom 1, DPR 1 and an
1840-pixel logical viewport. Screenshots show the play button's bright area
increasing from 46x46 to 94x94 physical pixels (inside its 48- and 96-pixel
antialiased bounds). Physical clicks opened Picture and entered/exited
fullscreen. The title bar retained its scale 2 and 37-pixel logical inset.
