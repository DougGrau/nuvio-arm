# Upscaling shaders

Neural-network luma doublers used by the Picture panel's "AI upscaling" setting. They run on the GPU inside
mpv's renderer, before colour conversion, so SDR and HDR video both pass through the normal output path.
Each shader only activates when the video is shown at more than 1.3 times its own size.

`shaders.S` embeds these files in `libplayer_bridge.so`. The bridge writes the selected one to
`$XDG_CACHE_HOME/nuvio/shaders/` and passes that path to mpv's `glsl-shaders` option.

| File | Setting | Source | Licence | SHA-256 |
| --- | --- | --- | --- | --- |
| `FSRCNNX_x2_8-0-4-1.glsl` | Fast | igv/FSRCNN-TensorFlow release 1.1 | LGPL-3.0-or-later (file header) | `e800dbc5c1c95185cc82216c597724533ff5f2880179f256eef600f03e8dc2ae` |
| `FSRCNNX_x2_16-0-4-1.glsl` | Quality | igv/FSRCNN-TensorFlow release 1.1 | LGPL-3.0-or-later (file header) | `d5a24a271e5d9a3f7f7a053b150c460a44c25b3cf7f770857d57cc3a2e1c9965` |

The files are unmodified copies.

Only fragment shaders can be used. The main player renders through mpv's OpenGL render API, and
ArtCNN (Artoriuz/ArtCNN, compute shaders with mid-file `#extension` lines) fails to compile there and
aborted the player when selected. Under Vulkan it ran, at 38 ms per 1080p frame for `C4F16` and 240 ms
or more for `C4F32` on the Adreno X1-85.
