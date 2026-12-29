# Game Boy CUDA

The CUDA kernel runs Gambatte's SM83, memory bus, MBC1, PPU, joypad, timers, DMA and sound timing for each console. Battle Bull's cartridge supplies the game logic. The playable profile is `BattleBull-GameBoy-v0` from `1Player.Engine.Level1`. The original JSON scenario rewards increases in the four-byte decimal score and ends the episode at zero lives.

## Build and run

Use Linux, CUDA 12 or newer, CMake 3.24 or newer, WASI SDK 25.0 and WABT's wasm2c 1.0.34. Set `WASI_SDK_PREFIX` to the extracted SDK and put `wasm2c` on your path. These tools run at build time. The resulting `stable_retro._gb_cuda` extension includes the host loader and the CUDA kernel.

```sh
export WASI_SDK_PREFIX=/path/to/wasi-sdk-25.0
CMAKE_ARGS="-DBUILD_GPU_GB=ON" python -m pip install -e .
```

Import your own matching Battle Bull cartridge using the ordinary Stable Retro workflow. The implementation uses a deterministic DMG power-on profile without a boot ROM.

```python
import numpy as np
import stable_retro as retro

with retro.make_vec("BattleBull-GameBoy-v0", 32) as batch:
    ram, _ = batch.reset()
    buttons = np.zeros((32, batch.num_buttons), dtype=np.uint8)
    buttons[:, batch.buttons.index("RIGHT")] = 1
    ram, rewards, terminated, truncated, infos = batch.step(buttons)
    if (terminated | truncated).any():
        batch.reset(mask=terminated | truncated)
```

## State and execution

The build compiles the pinned Gambatte C++ into a wasm32 module. This gives console data a relocatable layout. At build time the generator translates this module twice. Native host code loads the ROM, imports legacy Gambatte states and prepares the initial 1 MiB memory image. The CUDA frame routine uses the same memory offsets and callback indices, so each active CUDA thread can advance a private copy of that image. Input, CPU instructions, sound timing and pixels advance on the device during gameplay. The host diagnostic uses the native translation for frame-by-frame comparisons with the original libretro core.

The scheduler retains Gambatte's sample and frame counters, including calls that repeat the previous video frame. A masked gameplay reset loads the original save state over the selected consoles' current state, preserves the counters and video buffer, and advances one neutral frame. The native ROM-only and MBC1 diagnostics also support hardware reset. For MBC1 with battery RAM the reset preserves each console's private 8 or 32 KiB backing store.

Training retains no input or reset history. On request, a checkpoint captures each console's current 1 MiB arena, including the scheduler counters, battery RAM and previous video frame. It stores a 512-byte bitmap and a 256-byte XOR difference for each page that changed relative to the local starting image. Unchanged cartridge data contributes no payload. Machine references are wasm32 offsets and table indices. The snapshot binds the data to the module, ROM, starting state and console count.

Capture and restore work scale with the number of consoles independently of elapsed frames. The encoded arena payload is at most 1 MiB + 512 bytes per console. Restore stages one additional 1 MiB of device memory per console before committing the batch. Older `gambatte-inputs-v1` checkpoints still load by replaying their saved inputs once. The next capture writes the bounded `gambatte-arenas-v2` format.

Each RAM observation contains 24,864 bytes. The CPU frontend concatenates VRAM (8 KiB), its cartridge-RAM window (8 KiB), work RAM (two 4 KiB banks), OAM (160 bytes) and high RAM (128 bytes). The cartridge window reads as zero for Battle Bull. Raw video is 144 × 160 RGB. The SB3 path also supports 84 × 84 grayscale. The public backend qualifies the stock Battle Bull ROM and starting state. Game Boy Color, RTC cartridges, other bank controllers and link peripherals are outside this profile.

## Verification

```sh
STABLE_RETRO_REQUIRE_CUDA=1 STABLE_RETRO_REQUIRE_REFERENCE_ROMS=1 scripts/test-python.sh tests/test_python/test_gpu_gameboy.py
python -m scripts.benchmark_battlebull_ppo cpu runs/bull-cpu --num-envs 33 --repeat 12 --rollouts 3
python -m scripts.benchmark_battlebull_ppo cuda runs/bull-cuda --num-envs 33 --repeat 12 --rollouts 3
python -m scripts.evaluate_battlebull_ppo runs/bull-cuda --samples 8 --verify-cuda
```

The differential compares every frame of three 10,000-frame Battle Bull traces against native Gambatte. It covers score changes, four game overs, masked resets and a reset on a duplicate-video call. Additional tests exercise bank switching, independent battery RAM, snapshot replay in a fresh process, gray84, device views and episode boundaries during action repeat.

The four bundled Mooneye diagnostics agree between native Gambatte, the host adaptation and CUDA. The divider and OAM DMA start tests also report hardware success. Stock Gambatte fails the timer `tim00` assertion (D is 05, expected 04) and the PPU `intr_2_mode0_timing` assertion (D is 02, expected 01). These are recorded as expected failures in the hardware tests. The commercial gameplay comparison uses exact CPU output throughout.

## Battle Bull training

On an RTX 4060 Ti 16 GB, seed 42 collected 10,027,008 PPO decisions with 256 CUDA consoles at one raw frame per decision. The run took 39 min 11 s including warm-up and averaged 4,266 decisions/s after warm-up, including optimizer updates. It used four stacked grayscale frames, the original score reward, three lives and a 10,000-frame time limit. Across 1,137 ended episodes, 528 reached game over and 609 reached the time limit. Only 1,507 decisions earned a reward. The highest training score was 4,200. The checkpoint reloaded with the same policy weights.

Stock CPU Gambatte evaluated the saved policy, its initial weights and uniform random actions from the same Level 1 start. Each used independent action-sampling seeds 1000–1007 and one raw frame per action. The trained policy scored less than both controls and had at least four enemies remaining throughout every episode. CUDA replayed all 2,943 decisions of the first trained episode and matched the CPU images, score, lives, enemies, rewards, and episode boundary.

| Policy | Mean raw return | Median | Scoreless games | Time limits |
| --- | ---: | ---: | ---: | ---: |
| Random | 1,125 | 1,100 | 1/8 | 0/8 |
| Untrained PPO | 850 | 900 | 2/8 | 1/8 |
| Trained PPO | 112.5 | 0 | 5/8 | 2/8 |

Holding each action for 12 frames made scoring easier to observe. The matched 16,896-decision pilots produced identical episode scores on CPU and CUDA, with 100 rewarding decisions and 25 game overs. Every finished episode scored, with a mean of 1,260 points. The fixed-input CPU trace first scored at frame 853 with seed 42 and frame 1,292 with seed 119. Neutral input scored zero over 10,000 frames.

In a separate evaluation at 12-frame repeat using the same eight action seeds, the short CUDA pilot averaged 1,287.5 points, random actions averaged 1,075 and the untrained PPO policy averaged 575. The pilot scored in six games. These figures describe one training seed and one starting level.

For matched throughput, three fresh runs used 33 environments, 12-frame action repeat, the same seed and the same CUDA CNN policy. Each ran a 4,224-decision warm-up and a timed 4,224-decision PPO rollout and update. All six runs produced identical final weights. CPU emulation on the Ryzen 9 7950X was 10.3 times faster on this workload.

| Emulator | Median PPO decisions/s | Range | Median raw frames/s | Peak host PSS across workers | Peak GPU memory |
| --- | ---: | ---: | ---: | ---: | ---: |
| CPU Gambatte, 33 subprocesses | 2,183 | 2,032–2,236 | 26,190 | 3.25 GiB | 388 MiB |
| CUDA Gambatte, 33 consoles | 213 | 212.65–212.75 | 2,553 | 1.86 GiB | 2,012 MiB |

The vendored Gambatte revision is `4b98cd4d8ad13de9e08fe583ed814f76d800a0d1`, with Stable Retro source tree `106992fef4e9892affcee2a5682ac45005081945`. The generator verifies its input digest before compiling. Gambatte is copyright Sindre Aamås and contributors, licensed under GPL version 2. The native module exposes the full license as `machine_license`. [Gambatte license](../../gb/COPYING) · [Mooneye test license](../../gba/cinema/gb/mooneye-gb/LICENSE)


### Audio output mixing

Set `mix_audio=False` in `retro.make_vec()` to skip writing unused samples
in the CUDA Game Boy batch. Use `batch.mix_audio = True` or `False` between
decisions to change the setting for subsequent frames. The default is
`True`. Both modes advance the sound hardware and its sample counters.
The option controls internal PCM writes. The GPU API exposes RAM and images.
The CPU emulator and the saved machine format keep their existing behavior.

For the stock PPO benchmark, select this mode with `--no-audio-mix`:

```sh
python -m scripts.benchmark_battlebull_ppo cuda /tmp/battlebull --num-envs 256 --repeat 12 --rollouts 2 --info-policy terminal --no-audio-mix
```
