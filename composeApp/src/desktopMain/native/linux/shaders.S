/* Embeds the upscaling shaders (see shaders/README.md). Assemble with -I pointing at this directory. */
    .section .rodata
    .macro shader name, file
    .global \name
    .global \name\()_end
    .balign 8
\name:
    .incbin "\file"
\name\()_end:
    .byte 0
    .endm
    shader nuvio_shader_fsrcnnx8, "shaders/FSRCNNX_x2_8-0-4-1.glsl"
    shader nuvio_shader_fsrcnnx16, "shaders/FSRCNNX_x2_16-0-4-1.glsl"
    .section .note.GNU-stack,"",%progbits
