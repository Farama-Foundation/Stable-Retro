---
name: port-gpu-emulator
description: "Port or review emulator logic for Stable Retro's batched GPU backend. Use when adding GPU system support or changing explicit machine state, CUDA/HIP boundaries, snapshot layouts, or optional GPU builds. Not for ordinary CPU/libretro integration or game data alone."
---

# Port a GPU Emulator

Extend the opt-in batch runtime without replacing the CPU/libretro path.
For ordinary CPU core integration, use
[add-emulator-platform](../add-emulator-platform/SKILL.md).

## Establish the contract

1. Read the relevant repository instruction files, the
   [porting contract](references/porting-contract.md), and current
   [GPU documentation](../../../docs/gpu_emulation.md).
2. Record the platform ID, source revision/tree and license, selected
   ROM/state identities, region, mapper/cartridge hardware, controllers,
   RAM layout, scenario operations and intended hosts/devices.
3. Keep the scope explicit. Supporting one cartridge does not qualify every
   game, mapper, peripheral or legacy save state. Use legally available local
   reference games and source-available diagnostics; do not download or commit
   commercial ROMs, BIOS files or unlicensed fixtures.

## Implement incrementally

1. Preserve an unmodified CPU oracle and deterministic input traces before
   changing execution or layout. Pin the source inputs of generated adapters.
2. Build an explicit-state host adaptation first. Inventory mutable globals,
   static locals, callbacks, caches and pointers; make every mutable console
   component independent. Share only proven immutable data.
3. Port the smallest runnable machine to the selected device backend. Preserve
   CPU-visible timing, bus effects and interrupts even without audio output.
   Treat launch geometry and state layout as experiments, not correctness rules.
4. Add validated snapshots, reset boundaries, device-view ownership and producer
   synchronization. Exercise invalid inputs and constructor/close failure paths.
5. Connect the existing batch/scenario/SB3 interfaces and optional build/package
   paths. Keep CPU imports and builds independent of GPU toolkits and trainers.
   Preserve existing platform IDs and CPU core mappings.
6. Use [qualify-gpu-emulator](../qualify-gpu-emulator/SKILL.md) for differential
   execution, training and any performance claims. Stop and investigate
   unexplained divergence rather than relaxing comparisons.

## Handoff

Document source provenance, supported and rejected configurations, build
commands, snapshot compatibility, exact validation results and untested
hardware. Distinguish implemented backends from discovery stubs. Do not start
another platform or advertise AMD support merely because CUDA passed.
