# Nuvio ARM 0.1.36~alpha+local13

Press F on Home, details or during playback to enter fullscreen; release and
press F again to return to the window. The shortcut also works when a Picture
button or slider has keyboard focus. Holding the key does not repeatedly
toggle fullscreen, and typing in Search or other text fields is preserved.

The player recognizes both the physical `KeyF` code and the `f`/`F` key values
forwarded through the native GTK input path. Text-entry fields and modified
letter shortcuts keep their existing behavior. Fullscreen uses the same native
action as the on-screen button. Outside playback, the main window handles
unconsumed F presses after normal component input. It checks the focused
component's active input-method session to avoid intercepting text entry.

Only `player-ui/controls.js` and the main-window shortcut classes inside the
application JAR change from local12. The native player, HDR output, larger
controls and title-bar fix remain as shipped in local12. Compile
`DesktopAppFullscreen.kt` against the matching application dependencies and
overlay `DesktopAppFullscreenKt` and its focus-listener class; preserve the
existing controller, state, module metadata and unrelated archive entries.
Replace the controls resource with its current source version, then package
the staged image using the normal ARM release command.

Validated with actual keyboard input in an isolated GNOME Wayland session:
F entered fullscreen and the next press exited on Home, details and playback.
Typing `f` into Search inserted the letter without any fullscreen transition.
Holding F on Home, or during playback with the HUD hidden, produced only one
transition; a new press after release exited fullscreen. Playback did not
double-toggle through the window handler. Picture-menu focus, JavaScript
syntax, Kotlin compilation and the staged JAR contents were also checked.
