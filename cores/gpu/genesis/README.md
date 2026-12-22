# Genesis Plus GX on CUDA

This optional, **non-commercial** derivative executes the complete selected
Airstriker, Mortal Kombat II and Sonic the Hedgehog machines on CUDA. It is not a CPU-worker fallback. The original
libretro core and NES implementations are unchanged.

The supported configuration is deliberately narrow: Linux x86-64, CUDA 12.8,
RTX 4060 Ti (`sm_89`), and these local ROM/starting-state pairs:

| Integration | State |
| --- | --- |
| `Airstriker-Genesis-v0` | `Level1` |
| `MortalKombatII-Genesis-v0` | All 35 bundled states; default `Level1.JaxVsBaraka` |
| `SonicTheHedgehog-Genesis-v0` | All 17 bundled states, default `GreenHillZone.Act1` |

Other games/states, cartridge hardware, BIOS configurations, platforms, and
graphics architectures are not qualified. MK2's Very Easy/Very Hard progressions,
bosses and alternate fighters are included. Its `.2P` state is loadable with only
player one controlled; two-agent input is still unsupported. The constructor
rejects unlisted ROM/state hashes. AMD remains outside this implementation.

## Machine and observations

`generate_machine.py` checks the pinned original-source hashes, preprocesses each
translation unit, and places mutable globals in explicit per-environment
`Machine` contexts. The original 68000/Z80 engines, Genesis memory buses,
controller I/O, VDP/FIFO/DMA/interrupts, renderer, frame scheduler, PSG, and YM2612
execute on the device. Callback tables contain device-bound member functions;
they never contain copied host function addresses.

One thread advances one independent machine. ROM and immutable constants are
shared; mutable caches and state are private. Each machine currently occupies
approximately **1.25 MB**, before frame/output buffers. Renderer priority,
sprite-name and bitplane lookup tables are evaluated at build time using the
pinned core's original functions. Their qualified fingerprint is checked before
emitting shared read-only host/device data. This removes **641 KiB per machine**
and avoids rebuilding those tables on every reset; VRAM, decoded pattern caches,
palette state and line buffers remain private. The layout is still not an
optimized structure-of-arrays interpreter.

Launch geometry now uses small, batch-size/device-dependent blocks to expose
more independently scheduled instruction streams. `set_execution_width(width)`
is an internal profiling override for powers of two in 1..128. Compiler
`ptxas -O3` was measured slower than `-O1` on the reference workloads, so the
existing compiler setting is retained.

Only PCM output/resampling sinks are omitted. Sound-chip updates, status, and
clock progression remain active. Lua and a training loop are not part of this
native module. Unselected hardware entry points set explicit faults; they do not
pretend that missing registers succeeded.

Important reference details:

- `RetroEnv.reset()` loads the state **and advances one no-input frame**.
  Native construction imports the state without that advance;
  `reset_envs(mask, advance=True)` implements the Python reset boundary.
- Native RAM is contiguous canonical big-endian bus bytes at `0xff0000`,
  shape `(N, 65536)`. The CPU extension exposes native word-swapped backing:
  on little-endian hosts compare with
  `cpu.get_ram().reshape(-1, 2)[:, ::-1].copy().reshape(-1)`.
- RGB is the uncropped `(N, 224, 320, 3)` image. RGB565 conversion reproduces
  the CPU extension's left shifts, **not** low-bit replication.
- The actual CPU runtime disables 68000 address errors through its libretro
  options. Airstriker consequently uses odd word accesses. The CUDA bus performs
  equivalent bytewise native-word accesses, including the original work-RAM /
  boot-ROM boundary, rather than issuing misaligned GPU loads or introducing
  exceptions absent from the reference.
- An explicit deferred 68000 exception mechanism replaces `setjmp`/`longjmp`;
  it is not exercised by this qualified, address-errors-disabled configuration.
  General exception support is not claimed.
- Z80 DD/FD chains use bounded iterative dispatch. More than 32 prefixes produces
  fault 4 instead of overflowing the CUDA stack.
- `standard_cart.inc` preserves ordinary ROM mapping and the original fallback
  SRAM mapping only for cartridges of at most 2 MiB. MK2's 3 MiB ROM has no SRAM
  declaration and must remain readable above `0x200000`. Each pinned profile also
  supplies its controller declaration: MK2 includes the six-button capability.
  Imported game settings are unchanged.

## Build

From the repository root, with CUDA and Python development headers installed:

```sh
venv/bin/python cores/gpu/genesis/build.py \
  --nvcc /path/to/cuda/bin/nvcc --arch 89
```

The helper builds `stable_retro._genesis_cuda` and the separate CPU diagnostic
oracle. It uses bundled pybind11 headers, C++14, `-arch=sm_89`, and
`-Xptxas=-O1`. Compiler intermediates stay in `cores/gpu/genesis/build`.
`--cpu-only` builds only the original instruction diagnostics.

By default, the extension is published in the source `stable_retro` directory.
For CMake or wheel staging, supply the destination package directory directly:

```sh
venv/bin/python cores/gpu/genesis/build.py \
  --nvcc /path/to/cuda/bin/nvcc --arch 89 \
  --output-dir build/lib/stable_retro
```

The output is `<output-dir>/_genesis_cuda${EXT_SUFFIX}`, using the invoking
Python's ABI. Relative destinations resolve against the caller's working
directory. Missing directories are created. Publication uses a sibling staging
file and atomic replacement, including when the destination is on a different
filesystem; failed compilation leaves any existing extension untouched.
Generated sources, compiler intermediates, and the CPU oracle remain under
`cores/gpu/genesis/build`.

The root optional custom target can keep invoking this helper: no separate
Genesis CMake subdirectory is required. New source dependencies include
`generate_machine.py`, `machine_source_hashes.json`, `standard_cart.inc`,
`machine.cu`, `machine_support.h`, `machine_snapshot.h`, and the shared
`stable_retro/gpu/genesis_profiles.json` manifest. The generator produces
`build/reference_profiles.h` from that manifest; do not edit the generated
allowlist or maintain a separate copy of its hashes in C++.

For isolated development, after running `generate_machine.py`:

```sh
TMPDIR="$PWD/cores/gpu/genesis/build" nvcc \
  -std=c++14 -O2 -Xptxas=-O1 -arch=sm_89 --shared \
  --compiler-options=-fPIC -DGENESIS_MACHINE_STANDALONE \
  -Isrc -Ithird-party/pybind11/include -I/usr/include/python3.12 \
  cores/gpu/genesis/machine.cu \
  -o cores/gpu/genesis/build/_genesis_machine_cuda.so
```

No generated header, object, binary, ROM, or state should be committed.

## Native Python API

```python
import gzip
import numpy as np
from stable_retro import _genesis_cuda

batch = _genesis_cuda.Batch(num_envs, rom_bytes, gzip.decompress(level1_bytes))
batch.reset_envs(np.ones(num_envs, dtype=np.uint8))
batch.step(np.zeros(num_envs, dtype=np.uint16))
ram = batch.ram()       # owned NumPy uint8 (N, 65536)
rgb = batch.render()    # owned NumPy uint8 (N, 224, 320, 3)
state = batch.capture_state()
batch.restore_state(state)
batch.close()
```

- `step(actions)` accepts contiguous `uint16` masks `(N,)` in Stable Retro bit
  order `[B,A,MODE,START,UP,DOWN,LEFT,RIGHT,C,Y,X,Z]`, advancing one frame.
  Action restriction/filtering belongs in the shared Python layer.
- `step_device(actions)` accepts a contiguous CUDA-array-interface `<u2` array
  on the batch device; device action masks are not staged through host memory.
- `reset_envs(uint8_mask, advance=True)` changes only selected environments.
  `advance=False` restores the pre-frame legacy state.
- `ram_device()` and `frames_device()` expose live CUDA-array-interface and DLPack views.
  Views retain allocation ownership, including after `Batch.close()`.
- Native `capture_state()` returns named NumPy arrays plus a schema ID.
  `capture_state(as_bytes=True)` and public `get_state()` use byte strings
  for the same machine fields. The loader accepts both representations.
  Pointers become validated region offsets and callbacks become typed IDs.
  Checkpoints can be pickled and restored into another equal-sized batch built
  with the same schema and ROM/initial-state hashes; no host/device virtual
  address is part of the format. Cross-game restores fail before mutation.
  The shared-render-table optimization changes this schema: snapshots from the
  older per-console-table build must be recreated. Original CPU starting states
  and SB3 policy checkpoints are unaffected.
- `validate_state(state)` validates without changing the machine.
  `restore_state(state)` validates before committing. This is an internal,
  schema-versioned format, not an upstream Genesis Plus GX save-state format.
  Restore only trusted snapshots produced by this backend; structural validation
  does not prove every manually modified hardware register is valid.
- `faults()` returns per-environment `uint32` faults. Any nonzero value invalidates
  emulation; it is **not** an episode termination. Generated
  `build/machine_inventory.json` names unsupported-function fault codes.
- `current_device()` / `device_count()` report CUDA devices. Operations reject
  using a batch under a different current device. `close()` is idempotent.
- `debug()` provides development registers/timing, not a public snapshot format.

The module readiness flag is set only after the complete machine acceptance
suite passes. Shared factories should continue to check that flag.

## Differential validation

Tests use only locally available media; no game content is added here.

```sh
TMPDIR="$PWD/cores/gpu/genesis/build" PATH="$PWD/venv/bin:$PATH" \
  scripts/test-python.sh tests/test_python/test_gpu_genesis_cpu.py \
  tests/test_python/test_gpu_genesis_cuda.py -q
```

Airstriker whole-machine acceptance compares **every RAM byte and every raw RGB pixel**
against the unmodified CPU emulator, not a screenshot hash tolerance:

- 1,800 pulsed-B / left-right sweep frames, including positive score and death;
- 1,300 no-input frames including termination, and 600 random-input frames;
- independent 33-instance batches crossing a warp boundary and selective reset;
- named, pickled cross-batch/cross-process replay and rejected malformed snapshots;
- device actions, device observations, and retained-view allocation lifetime.

The meaningful scoring trace uses `B=(frame % 8 < 4)` and
`RIGHT=(frame % 240 < 120)`, with LEFT opposite. Continuously held fire is not an
adequate scoring test. Scenario checks use score at `0x24e`, lives at `0x25a`,
and game-over at `0x266`, including the reference's nonnegative score reward.

The earlier standalone run passed reset plus 1,800 consecutive exact frames.
The transformed host machine also completed the same trace under ASan/UBSan.
The maintained pytest suite supersedes those exploratory checkers. To test a
standalone build, set `STABLE_RETRO_GENESIS_TEST_LIBRARY` to its absolute path.

The integrated command above passed **all 30 tests in 117.03 seconds** on the
specified RTX 4060 Ti, including all seven whole-machine cases and 23 independent
CPU-engine cases.

The following timing tables are historical, before launch, image-preprocessing
and shared-table optimizations. See
[optimized performance](../../../docs/gpu_emulation.md#optimized-performance)
for current paired full-PPO and collection measurements.

Original native-only randomized-control measurements (20 timed steps, four warm-ups;
includes device RAM/RGB extraction, excludes host observation downloads and
policy/training) were:

| Environments | Batch step | Aggregate frames/second |
|---:|---:|---:|
| 1 | 27.2 ms | 36.8 |
| 32 | 100.9 ms | 317 |
| 128 | 102.6 ms | 1,248 |
| 1,024 | 109.6 ms | 9,342 |

These measurements do not establish a CPU speedup or end-to-end training rate.
They are Airstriker measurements, not Mortal Kombat II measurements.

Mortal Kombat II's `Level1.JaxVsBaraka` measurements on the same RTX 4060 Ti
(one frame per step) are below. These are aggregate env-steps/second, not
complete episodes/second:

| Environments | Native device work | Public NumPy RAM | Public NumPy RGB |
| ---: | ---: | ---: | ---: |
| 1 | 29.6 | 29.5 | 29.3 |
| 32 | 141 | 141 | 141 |
| 128 | 598 | 593 | 586 |
| 1,024 | 3,921 | 3,821 | 3,512 |

Each value is the median of three runs, each reset to the same state with 40
warm-up frames followed by 20 timed frames. NumPy seed 2026 selects independent
valid horizontal, vertical and combat-button combinations, excluding pause.
Native timing uses pre-uploaded CUDA masks and includes rendering plus device
RAM/RGB extraction. Public NumPy timings also include host action processing,
JSON scenarios, info dictionaries and observation downloads; even RAM mode
still renders. The public `step_device()` path measured approximately 3,975
env-steps/second at 1,024 consoles. Its small difference from native timing is
run-to-run variability, not evidence that extra scenario work makes emulation
faster.

At 1,024 consoles this is approximately 3.8 frames/second **per console** for
native work, with about 261 ms batch latency (268 ms RAM / 292 ms RGB).
Initialization, reset, warm-up, policy inference and training are excluded.
This short initial-battle benchmark does not predict every starting state's
performance or establish a CPU/end-to-end training speedup.

Mortal Kombat II's public reference acceptance additionally compares three
1,000-frame traces against CPU execution: chasing/crouching with pulsed B,
seeded independent random input (excluding pause), and no input. Every RAM byte,
raw RGB pixel, reward, termination and all nine info values agree. The combat
trace includes damage to both fighters and round termination. Tests also cover
all 4,096 scenario-filtered action masks, masked reset, device-action replay,
and native/public rejection of cross-ROM snapshots.
An additional parameterized sweep covers all 35 bundled starting states at
300 frames each, including alternate fighters, mirror matches, bosses and
Very Easy/Very Hard progression. It compares every RAM byte, pixel and scenario
result, replays a mid-trace snapshot, and verifies masked reset back to the
selected state. `STABLE_RETRO_GPU_STATE_REFERENCE_FRAMES` controls this sweep's
length independently of the default-state traces. Cross-starting-state
snapshots and modified/unlisted legacy states are explicitly rejected.

```sh
STABLE_RETRO_REQUIRE_CUDA=1 STABLE_RETRO_REQUIRE_REFERENCE_ROMS=1 \
  STABLE_RETRO_REQUIRE_SB3=1 PATH="$PWD/venv/bin:$PATH" \
  scripts/test-python.sh tests/test_python/test_gpu_mk2.py -q
```

Supply a legally obtained, locally imported MK2 ROM. Tests do not download or
redistribute game content. Its scenario action groups include START and permit
only one combat button at a time; the wrapper validates those groups and the
explicit no-op crop rather than ignoring them.

The 23 independent CPU instruction tests remain available. Their oracle links
the **unmodified** original C sources, separately from the CUDA extension.
They cover registers, RAM, cycles, interrupts, prefixes, and explicit diagnostic
faults; passing them alone is not whole-machine qualification.

Required repository regression commands:

```sh
TMPDIR="$PWD/cores/gpu/genesis/build" CMAKE_BUILD_PARALLEL_LEVEL=2 scripts/test-cpp.sh
TMPDIR="$PWD/cores/gpu/genesis/build" PATH="$PWD/venv/bin:$PATH" scripts/test-python.sh -q
```

The required native command passed **all eight suites** after the whole-machine
additions. The earlier Python baseline had two independently reproduced local fixture failures:
`test_load.py::test_state[MortalKombat2-Arcade-v0-]` (subprocess crash / occasional
timeout) and `test_roms.py::test_rom[MortalKombat2-Arcade-v0-]`
(`invalid extension for rom.zip`). These fixtures and CPU behavior were not changed.
The expanded-state Python run produced **7,144 passed, 48 skipped, and three
failures** in 1237.49 seconds, with CUDA, reference ROMs and SB3 required.
The failures were those two Arcade fixture issues and an intermittent CPU
Palette-Tech frame-advance RAM mismatch; both Palette-Tech cases passed in
isolation. CPU source was unchanged. All 56 MK2 cases passed, including the
35-state sweep and RAM/MLP and RGB/CNN PPO rollout/update smoke checks; these are
not full training runs. Fresh-process checkpoint restoration was also
verified separately (`test_named_checkpoint_cross_batch_replay_and_validation`,
1 passed).

The later optimization qualification passed 162 GPU/API/reference cases,
followed by 95 focused cases for the shared-table build, including interleaved
Airstriker/MK2 batches against the CPU reference. The final native build passed
all nine suites. A full Python rerun with only the two known Arcade checks
deselected passed 7,180 tests, with 48 skips; Palette-Tech passed that rerun.

Paired full PPO runs improved Airstriker from 2,235 to 4,035 steps/s over
2,097,152 transitions per variant at 1,024 consoles, and MK2 from 1,696 to
2,888 steps/s over 4,194,304 transitions per variant at 2,048 consoles.
Each pair produced identical trained parameter hashes and episode histories.
These gains require the public `image_format="gray84"` option, with stock SB3
still using host rollouts. The linked performance section records settings,
NES results and the important CPU-comparison limitations.

## Source, license, and redistribution

The source baseline is `cores/genesis`, Git tree
`f62e1f72959a56555c62c368872e39b628d577b0`.
`machine_source_hashes.json` pins all selected original units and headers.
Updating hashes requires reviewing the source transformation and rerunning the
differential tests, not simply blessing a changed tree.

The derivative retains Genesis Plus GX's **non-commercial** license and all
selected source notices, including Musashi and the Z80 engine. Full notices are
embedded in `machine_license`; diagnostic notices remain in `license`. Generated
files refer to these notices and the unmodified original source.

When distributing a binary, include the complete corresponding source required
by the upstream license: `cores/genesis`, this directory (including `.inc`,
`.json`, `.h`, `.cu`, and Python generators/build helpers), shared tooling in
`cores/gpu/common`, runtime headers in `src/gpu`, and other build components
such as bundled pybind11 and `stable_retro/gpu/genesis_profiles.json`.
That manifest is both packaged Python data and a native build input. Do not
ship an unaccompanied wheel or imply
commercial-use permission. This is not an MIT-licensed emulator port.

The complete accepted-state identities are in
`stable_retro/gpu/genesis_profiles.json`. Original default-reference identities:

| Input | SHA-256 |
|---|---|
| `rom.md` | `fed6d65a38576628db9061a7c4173ea50fbffebabad256e0654cbcd32a8c651f` |
| gzip `Level1.state` | `3a1510338b9f961808b4b64fd475260bfcd17ff1422038ad2691f882f1617ae8` |
| Decompressed state, 1,036,288 bytes | `915ee3eb5efe77ff692bfafbcef642820b0de371467a26cf7981d98f5fd618d1` |
| MK2 `rom.md`, 3,145,728 bytes | `e8d4514ebcb91e09ffa636268660e7b3e24317e95179c3a9572f58c40866b747` |
| MK2 decompressed `Level1.JaxVsBaraka.state`, 1,036,288 bytes | `11a6e7ce3b59ff6f66dcdc46ff9934235592be434d464533234a94c56d240038` |
