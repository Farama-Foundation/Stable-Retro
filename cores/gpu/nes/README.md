# FCEUmm CUDA adaptation

This experimental backend ports Stable Retro's existing FCEUmm core. It does
not contain NeSLE emulation code and is not a clean-sheet NES emulator.
The ordinary CPU core under `cores/nes` is unchanged.

## Source and redistribution

The source tree is pinned at
`3aaa3a62b80bbb3c3d5056aaac252c92724295bc`.
`source_hashes.json` verifies the selected C sources, headers and license.
Generation fails if that baseline changes.

The selected core source retains its GPL-2.0-or-later notices and the GPL
text in `cores/nes/Copying`. Generated headers identify the derivative and
embed the original notices in the extension's `machine_license` attribute.
Distribute the corresponding `cores/nes` sources, these adaptation/build
scripts, the shared declaration helpers under `cores/gpu/common`, and the
licenses with GPU binaries. Do not relabel the emulator as MIT.
No commercial ROM or save-state data is added.

## Implementation

`generate_machine.py` preprocesses the existing 6502/opcode, PPU/tile renderer,
APU, cartridge, pad, palette and state-table sources. File-static symbols are
renamed, mutable globals and static locals become `Machine` members, and
callbacks become instance-bound methods. One CUDA thread executes one console.
ROM/CHR storage is shared read-only; CPU/PPU RAM and cartridge RAM are separate
for every environment. Unsupported frontend/peripheral calls fault explicitly.
CUDA binding types live in `fceumm_cuda` to keep their pybind11 registrations
distinct from Genesis; both module import orders have regression coverage.

`machine.inc` supplies the NROM frontend, deterministic initialization,
bounded FCEU state import and device-safe memory helpers. APU frame counters,
IRQs and DMC DMA execute without producing PCM. The original PPU scanline
renderer runs even with RAM observations. The original default palette and
de-emphasis logic are quantized through the CPU core's RGB565 path.

For normal 6502 reads at `$8000–$FFFF`, the NROM port reads the mapped
program ROM page directly and updates the CPU data-bus latch. The page map
handles both mirrored 16 KiB and full 32 KiB cartridges. Reads below
`$8000` and DMA reads continue through FCEUmm's bus handlers. Existing
FCEUmm GPU snapshots retain their schema and replay across this change.

The current public profile remains NTSC `SuperMarioBros-Nes-v0` /
`Level1-1`. The low-level NROM entry point also accepts original in-memory
diagnostic ROMs. Other mappers, CHR RAM, PAL, peripherals and arbitrary public
starting states are not qualified. There is no BIOS requirement. AMD/HIP
remains an explicit stub; this is tested only on Linux x86-64 with CUDA.

Snapshots contain named byte fields, schema/ROM/start-state identities and
region-relative pointers plus callback IDs, never raw addresses. Restore
validates a separate staging allocation before changing the live consoles.
Native snapshots from the previous NeSLE backend are intentionally rejected.
Borrowed CUDA and DLPack views retain their Python batch owner.

## Build and qualify

Build the NES extension and shared CUDA scenario runtime from the repository
root. Architecture 89 selects the RTX 4060 Ti used for qualification.

```sh
CUDACXX=/path/to/cuda/bin/nvcc \
CMAKE_ARGS="-DBUILD_GPU_NES=ON -DSTABLE_RETRO_CUDA_ARCHITECTURES=89" \
python -m pip install -e .

STABLE_RETRO_REQUIRE_CUDA=1 \
STABLE_RETRO_REQUIRE_REFERENCE_ROMS=1 \
STABLE_RETRO_REQUIRE_SB3=1 \
STABLE_RETRO_GPU_REFERENCE_FRAMES=6000 \
scripts/test-python.sh tests/test_python/test_gpu_cuda.py
```

For host-port diagnostics, run `python cores/gpu/nes/build.py --host-only`.
CPU-only host-port execution and real CUDA execution must both be compared against
the unmodified libretro core. Pixel/RAM/scenario parity precedes training or
performance claims. Stock SB3 continues through the existing NumPy VecEnv
adapter; this does not make its rollout collector GPU-resident.

Qualification on RTX 4060 Ti / CUDA 12.8 includes three 6,000-frame Mario
traces with exact RAM, RGB, reward, done and info parity; three 500-frame
host-port comparisons; and CPU/GPU DMC DMA/IRQ diagnostics. Snapshot replay
in a fresh process, 33-console masked resets, CUDA/DLPack ownership and actual
SB3 RAM/CNN updates also pass. Machine state is approximately 3.49 MB per
console before output buffers and checkpoint staging.

### NROM read performance

On an RTX 4060 Ti with Mario at `Level1-1`, direct program ROM reads increased
native throughput from 25,285 to 29,673 frames/s over the CUDA build at
`ab59200a` (+17.4%). These are medians of three runs per build at 512 consoles,
with 64 warm-up and 64 timed frames. Each run used the same independent
per-console action trace. Timing includes rendering and device RAM/RGB
extraction.

At 128 consoles, SB3 CNN PPO throughput increased from 3,569 to 3,759
decisions/s across two pairs of runs. The paired gains were 8.8% and 1.9%
with build order reversed. Each run used seed 42, four stacked gray84 frames,
one raw frame per decision, 128 decisions per rollout per console, minibatches
of 256 and four optimizer epochs. Timing includes two complete rollouts and
updates after one warm-up update. All four runs produced identical final
policy weights.

### Opt-in NES launch width during PPO

With direct ROM reads enabled and 2,048 Mario consoles on the RTX 4060 Ti,
one CUDA thread per block improved SB3 PPO throughput by 5.0% over the
four-thread default. The paired gains were 5.2% and 4.8% with
run order reversed. Both widths used the same binary and PPO settings as above.
Each run timed 524,288 decisions after one warm-up rollout. The timer
synchronized CUDA at the collection and optimizer boundaries. All four
runs produced identical final policy weights.

| Threads per block | Mean collection per rollout | Mean optimizer time per rollout | PPO decisions/s |
| ---: | ---: | ---: | ---: |
| 4 | 24.04 s | 26.60 s | 5,176 |
| 1 | 21.91 s | 26.33 s | 5,434 |

Native stepping was also faster with one thread per block for both independent
and shared actions at 2,048, 2,049, 2,560 and 3,072 consoles. At 1,024 consoles,
forcing one thread reduced native throughput by 23% with independent actions.
The backend uses the shared launch heuristic by default.

To reproduce the measurements, import the qualified Mario ROM and build the
CUDA NES extension. The PPO runs also require CUDA-enabled PyTorch, SB3 and
OpenCV. Run the following commands sequentially from the repository root:

```sh
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
python -m scripts.benchmark_mario_cuda native 512
python -m scripts.benchmark_mario_cuda ppo 128
python -m scripts.benchmark_mario_cuda ppo 2048 --execution-width 4
python -m scripts.benchmark_mario_cuda ppo 2048 --execution-width 1
```

For the ROM-read comparison, run the first two workloads against each build
with the same benchmark script. For the launch-width comparison, repeat the
last two runs in reverse order. The command reports a final RAM hash in native
mode and a final policy-weight hash in PPO mode.
