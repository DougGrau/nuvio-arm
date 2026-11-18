# Nuvio ARM 0.1.36~alpha+local13

Press F during playback to enter fullscreen; release and press F again to
return to the window. The shortcut also works when a Picture button or slider
has keyboard focus. Holding the key does not repeatedly toggle fullscreen.

The player recognizes both the physical `KeyF` code and the `f`/`F` key values
forwarded through the native GTK input path. Text-entry fields and modified
letter shortcuts keep their existing behavior. Fullscreen uses the same native
action as the on-screen button.

Only `player-ui/controls.js` inside the application JAR changes in the prepared
image. The native player, HDR output, larger controls and title-bar fix remain
as shipped in local12. Package the staged image using the normal ARM release
command after replacing that resource with its current source version.

Validated with actual keyboard input in an isolated GNOME Wayland session:
F entered fullscreen, the next press exited, and holding F for two seconds
with the HUD hidden produced only one transition. A new press after release
then exited fullscreen. JavaScript syntax and the staged JAR contents were
also checked.
