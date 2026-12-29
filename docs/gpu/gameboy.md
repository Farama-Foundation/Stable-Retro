# Game Boy (Gambatte)

The CUDA backend runs the monochrome Game Boy version of Battle Bull. Import
the cartridge as `BattleBull-GameBoy-v0`. Its starting state is
`1Player.Engine.Level1`. [Importing ROMs](../getting_started.md#importing-roms)

## Build the loader and frame kernel

In addition to the [CUDA build prerequisites](../gpu_emulation.md#build), install
WASI SDK **25.0** and put WABT's **wasm2c 1.0.34** on your `PATH`. From the
repository root, point `WASI_SDK_PREFIX` at the extracted SDK and build Gambatte.

```sh
export WASI_SDK_PREFIX=/path/to/wasi-sdk-25.0
CMAKE_ARGS="-DBUILD_GPU_GB=ON" python -m pip install -e .
```

At build time, wasm32 gives the CPU loader and GPU kernel a common memory
layout. Data pointers are offsets into a console's 1 MiB memory image, and
both use the same callback table indices. At runtime, the native loader in
`_gb_cuda` reads the ROM and save state on the CPU, then a CUDA thread advances
each console. The installed backend runs without Wasmtime.

```python
import stable_retro as retro

with retro.make_vec("BattleBull-GameBoy-v0", 32, mix_audio=False) as batch:
    ram, _ = batch.reset()
```

Each RAM observation has 24,864 bytes. Raw RGB is `(144, 160, 3)` per console.
`mix_audio=False` skips writing PCM samples while keeping the sound hardware's
timing. The default is `True`.

## Resets and checkpoints

Gambatte can repeat the previous video frame. A masked reset restores the
starting state over the selected console's current memory, preserves its
frontend counters and video buffer, then advances one neutral frame.

A `gambatte-arenas-v2` checkpoint records which 256-byte pages differ from
the initial memory image and stores their XOR differences. Restore checks the
initial image's hash. When changing the loader, run the checkpoint-base test
even if the screen and RAM look correct. Older `gambatte-inputs-v1` checkpoints
restore by replaying their inputs once.

```sh
scripts/test-python.sh -q tests/test_python/test_gpu_gameboy.py::test_native_host_preserves_checkpoint_base
```

That test uses a bundled Mooneye ROM and can run on a machine with the compiled
extension and no GPU. With CUDA and the Battle Bull cartridge, run the full
suite to compare three 10,000-frame traces against CPU Gambatte.

```sh
STABLE_RETRO_REQUIRE_CUDA=1 STABLE_RETRO_REQUIRE_REFERENCE_ROMS=1 \
  scripts/test-python.sh -q tests/test_python/test_gpu_gameboy.py
```

Two Mooneye timing tests, `timer/tim00` and `gpu/intr_2_mode0_timing`, are
marked as expected failures. They also fail on the vendored CPU core.
[Battle Bull training measurements](../gpu_emulation.md#game-boy-battle-bull)
