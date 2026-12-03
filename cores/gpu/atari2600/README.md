# Stella Atari 2600 CUDA port

This port runs the vendored Stella 6502 interpreter, RIOT and TIA on CUDA. Each cartridge supplies its game logic. Each console has its own CPU registers, RAM, raster timing, controller inputs and framebuffers. Consoles share the ROM and immutable TIA lookup tables. The host diagnostic compiles the same machine with a C++14 compiler. The native smoke test runs the bundled 2 KiB Automaton demo for 120 frames and compares the program counter and all RIOT RAM with Stella.

The source is Stable Retro's `cores/atari2600` tree `cbc7a4ee5381b891524884ff3a13767f4775aae8`, recorded from upstream commit `b0b63615fc2c7a30470fc1ac31ffdc18fdf4518b`. The build checks each adapted source file against `source_hashes.json`. Stella is copyright 1995–2014 Bradford W. Mott, Stephen Anthony and the Stella Team. The source distribution contains the vendored sources and generator, and the module exposes the license through `machine_license`. [Stella license](../../atari2600/stella/license.txt)

## Qualified cartridges

`Pong-Atari2600-v0` uses the 2 KiB NTSC Video Olympics ROM and the one-player `Start` state. The Python and native loaders use the ROM and decompressed state hashes in the [profile](../../../stable_retro/gpu/atari2600_profiles.json). Import your own matching ROM with Stable Retro. The left controller uses Stella's digital paddle mapping and repeat timing. UP and DOWN control player one. The public RAM window contains the 128 bytes at addresses 0x80–0xff. Raw RGB is 210 by 160 pixels. The shipped scenario rewards changes in player one's score differential and ends when either player reaches 21.

`Berzerk-Atari2600-v0` uses a 4 KiB NTSC cartridge and a left-port joystick with a fire button. Its score is a three-byte packed decimal value. Rewards follow score changes and the episode ends when the signed lives counter becomes negative. Both cartridges use the same RIOT RAM and RGB dimensions.

Reset imports `Start` and advances one neutral frame. A native checkpoint includes the raster, controller charge and repeat state for every environment. Use `get_state()` and `set_state()` to resume a rally exactly. The schema is tied to the generated machine and supported little-endian host. File I/O, property lookup and lookup-table construction run on the host. The adaptation retains TIA audio register writes and their cycle timestamps. Its public outputs are RAM and video. Qualification covers one controlled player and the two NTSC cartridges from their respective `Start` states.

## Reproduce the comparisons

Build from source with `CMAKE_ARGS="-DBUILD_GPU_ATARI2600=ON"` and a CUDA 12 toolkit. Run the gameplay test from the repository root after importing the ROMs.

```sh
scripts/test-python.sh tests/test_python/test_gpu_atari2600.py
python -m scripts.benchmark_pong_ppo cpu 8 runs/cpu
python -m scripts.benchmark_pong_ppo cuda 8 runs/cuda
python -m scripts.benchmark_pong_ppo cuda 512 runs/long --rollouts 152
python -m scripts.evaluate_pong_ppo runs/long --verify-cuda
python -m scripts.benchmark_pong_ppo cuda 512 runs/skip4 --frame-skip 4 --rollouts 38
python -m scripts.evaluate_pong_ppo runs/skip4 --verify-cuda
```

The gameplay tests compare 30,000 Pong frames and 9,000 Berzerk frames against the unmodified Stella libretro core and check rewards, game overs and masked resets. The Pong benchmark defaults to one frame per action. With `--frame-skip 4` it repeats the action for up to four frames, sums rewards and max-pools the final two RGB frames before preprocessing. Both modes use four stacked 84 by 84 grayscale images and stock SB3 PPO on the same GPU for both emulator backends. Each timing excludes one warm-up rollout and includes collection, preprocessing, inference and optimizer updates. Each run saves its model, rollout rates and final match score differentials.
