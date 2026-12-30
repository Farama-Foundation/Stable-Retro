# Stella CUDA port

[Atari 2600 build instructions, controls and reference tests](../../../docs/gpu/atari2600.md)

[generate_machine.py](generate_machine.py) adapts Stella's CPU, RIOT and TIA for
the host diagnostic and CUDA kernel. [source_hashes.json](source_hashes.json)
records the inputs from Stable Retro tree `cbc7a4ee5381b891524884ff3a13767f4775aae8`
(upstream commit `b0b63615fc2c7a30470fc1ac31ffdc18fdf4518b`).

Stella is copyright 1995–2014 Bradford W. Mott, Stephen Anthony and the Stella
Team. The extension exposes the license as `machine_license`. [Stella license](../../atari2600/stella/license.txt)
