# Genesis Plus GX CUDA port

[Genesis build instructions, supported states and RAM layout](../../../docs/gpu/genesis.md)

[generate_machine.py](generate_machine.py) builds the per-console machine from
the [pinned core sources](machine_source_hashes.json). Both the native loader and
the Python API use [genesis_profiles.json](../../../stable_retro/gpu/genesis_profiles.json)
for cartridge and starting-state hashes.

Genesis Plus GX retains its **non-commercial** license and component notices,
including Musashi and the Z80 engine. Binary distributions must include the
corresponding core source, this port, shared generator and runtime code, build
dependencies, profiles and notices. [Genesis Plus GX license](../../genesis/LICENSE.txt)
