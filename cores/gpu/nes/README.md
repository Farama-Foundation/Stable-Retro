# FCEUmm CUDA port

[NES build instructions, mapper support and reference tests](../../../docs/gpu/nes.md)

[generate_machine.py](generate_machine.py) turns FCEUmm's mutable globals into
per-console state. [machine.inc](machine.inc) implements the NROM frontend and
imports FCEU save states. The [source hashes](source_hashes.json) pin the inputs
from Stable Retro tree `3aaa3a62b80bbb3c3d5056aaac252c92724295bc`.

FCEUmm retains its GPL-2.0-or-later notices. Distribute the corresponding core
source, CUDA adaptation, shared build scripts and notices with derived binaries.
[FCEUmm license](../../nes/Copying)
