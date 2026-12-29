# NES (FCEUmm)

`stable_retro.make_vec("SuperMarioBros-Nes-v0", 32)` runs the NTSC Super Mario
Bros. cartridge from `Level1-1`. The CUDA port supports NROM (mapper 0) with
CHR ROM. Import the matching cartridge before creating a batch. [Importing ROMs](../getting_started.md#importing-roms)

From the repository root, enable the NES backend with the
[CUDA build prerequisites](../gpu_emulation.md#build) installed.

```sh
CMAKE_ARGS="-DBUILD_GPU_NES=ON" python -m pip install -e .
```

Each console has its own 6502, PPU, APU and 2 KiB of CPU RAM. Consoles share
the read-only cartridge data. The PPU still renders each scanline when the
observation is RAM. RGB observations crop eight pixels from each edge of the
256 × 240 frame, giving `(224, 240, 3)` per console.

## Checking a change to the core

FCEUmm's normal 6502 reads at `$8000–$FFFF` use the mapped PRG ROM page and
update the CPU's data-bus latch. For a 16 KiB NROM cartridge, both halves of
this window map to the same bank. DMA reads go through the bus handlers. To step
through the same machine in a C++ debugger, build the host diagnostic with
`python cores/gpu/nes/build.py --host-only`.

After importing Mario, run the three CPU/CUDA traces from the repository
root. They compare RAM, pixels and scenario results for running and jumping,
random input and idle input.

```sh
STABLE_RETRO_REQUIRE_CUDA=1 STABLE_RETRO_REQUIRE_REFERENCE_ROMS=1 \
  STABLE_RETRO_GPU_REFERENCE_FRAMES=6000 scripts/test-python.sh -q \
  tests/test_python/test_gpu_cuda.py -k test_nes_reference_accuracy
```

FCEUmm checkpoints store memory offsets and callback IDs. If you have a
checkpoint from the earlier NeSLE backend, start a new FCEUmm batch from
`Level1-1`.

## Profiling Mario

On an RTX 4060 Ti, direct PRG ROM reads raised aggregate throughput from
25,285 to 29,673 frames/s at 512 consoles (median of three runs, 64 warm-up
and 64 timed frames). For stock PPO at 2,048 consoles, one thread per block
gave 5,434 decisions/s versus 5,176 with four threads per block. At 1,024
consoles the one-thread setting reduced native throughput by 23% with
independent actions. The default chooses a launch width from the batch size
and GPU.

```sh
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
python -m scripts.benchmark_mario_cuda native 512
python -m scripts.benchmark_mario_cuda ppo 128
python -m scripts.benchmark_mario_cuda ppo 2048 --execution-width 4
python -m scripts.benchmark_mario_cuda ppo 2048 --execution-width 1
```
