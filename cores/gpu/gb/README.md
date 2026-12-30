# Gambatte CUDA port

[Game Boy build instructions, save states and reference tests](../../../docs/gpu/gameboy.md)

[build.py](build.py) builds [frontend.cpp](frontend.cpp) against the vendored
Gambatte sources. [host.cpp](host.cpp) loads cartridges and states.
[frame.cu](frame.cu) advances a frame on the GPU.

Gambatte is copyright Sindre Aamås and contributors, GPL version 2. The port
uses upstream commit `4b98cd4d8ad13de9e08fe583ed814f76d800a0d1` (Stable Retro
tree `106992fef4e9892affcee2a5682ac45005081945`). [Gambatte license](../../gb/COPYING) · [Mooneye test ROM license](../../gba/cinema/gb/mooneye-gb/LICENSE)
