# Experimental GPU emulation

This is a **partial implementation**, not a GPU replacement for the supported
libretro cores. The ordinary `make()`/`RetroEnv` path, CPU Lua support, and
`retro` compatibility imports remain unchanged.

| Component | Current implementation |
| --- | --- |
| Atari 2600 CUDA | Stella NTSC Pong (paddles) and Berzerk (joystick and fire) with their one-player `Start` states, RIOT RAM, RGB, masked resets and native snapshots |
| Game Boy CUDA | Gambatte DMG Battle Bull with MBC1, JSON score and lives, RAM/RGB, masked resets and replayable checkpoints |
| NES CUDA | FCEUmm CUDA port: batched Super Mario Bros., JSON scenarios, RAM/RGB, masked resets, snapshots, device stepping |
| Genesis CUDA | Batched Airstriker, Mortal Kombat II and Sonic the Hedgehog references, JSON scenarios, RAM/RGB, masked resets, snapshots, device stepping |
| AMD/HIP | Host-only discovery/selection stub; explicitly unimplemented |

The NES prototype is restricted to `SuperMarioBros-Nes-v0`, its reference
NTSC mapper-0 ROM and unchanged `Level1-1` state. Other ROMs/states fail
explicitly. There is no claim of general NES PPU/APU accuracy, other mapper
support, or a training speedup over a tuned CPU baseline.

The Genesis prototype supports the exact reference ROMs and unchanged states
listed below. It runs the adapted Genesis Plus GX machine on CUDA, including
both CPUs, VDP, controllers, bus scheduling and sound-chip timing.

| Integration | Supported state |
| --- | --- |
| `Airstriker-Genesis-v0` | `Level1` |
| `MortalKombatII-Genesis-v0` | All 35 bundled starting states; default `Level1.JaxVsBaraka` |
| `SonicTheHedgehog-Genesis-v0` | All 17 bundled starting states, default `GreenHillZone.Act1` |

The MK2 states include the Very Easy/Very Hard progressions, bosses and alternate
fighters. `Level1.LiuKangVsJax.2P` can be loaded, but only player one is
controlled; this does not add a second-agent API. Unlisted or modified state
files, other cartridges, regions and peripherals are not qualified.

Sonic's default JSON scenario rewards score increases and ends the episode at
zero lives. The separate `contest` and `xpos` scenarios require Lua and can be
used with the CPU environment.

## Source layout

| Directory | Responsibility |
| --- | --- |
| `cores/atari2600/`, `cores/gb/`, `cores/nes/`, `cores/genesis/` | Unmodified vendored CPU/libretro cores |
| `cores/gpu/atari2600/`, `cores/gpu/gb/`, `cores/gpu/nes/`, `cores/gpu/genesis/` | Maintained per-platform generators, pinned source hashes, machine implementations, snapshot codecs and license notes |
| `cores/gpu/common/` | Shared build-time declaration, callback and snapshot-code generation |
| `src/gpu/` | Shared runtime infrastructure, scenarios, image preprocessing and launch helpers |
| `stable_retro/gpu/` | Python batch API and stock SB3 adapter |

The GPU ports are first-party adaptations outside the vendored CPU trees.
Moving the ports and extracting their common generator tooling does not change
the machine snapshot schemas or public APIs.

## Build

The optional targets currently require Linux, a CUDA 12+ toolkit, and CMake
3.24+. The emulator targets and shared scenario evaluator use C++14. The reference runs use Linux x86-64.

```sh
CUDACXX=/path/to/cuda/bin/nvcc \
CMAKE_ARGS="-DBUILD_GPU_GENESIS=ON -DSTABLE_RETRO_GENESIS_CUDA_ARCH=89 -DSTABLE_RETRO_CUDA_ARCHITECTURES=89" \
python -m pip install -e .
```

The Game Boy build uses WASI SDK 25.0 and wasm2c 1.0.34 at compile time. The resulting CUDA extension includes a native loader for ROMs and Gambatte save states. See `cores/gpu/gb/README.md` for the build and qualification commands.

Enable each platform independently with `-DBUILD_GPU_GB=ON`, `-DBUILD_GPU_ATARI2600=ON`, `-DBUILD_GPU_NES=ON` or `-DBUILD_GPU_GENESIS=ON`.

`capabilities()` checks the native ABI of each installed emulator and the shared
scenario runtime before probing the device. If an editable install contains an
incompatible extension, its platform entry names the module and the CMake option
to use when rebuilding. Restart the Python process after rebuilding to load the
new extensions.

Architecture `89` is the tested RTX 4060 Ti. Use the appropriate architecture
for another GPU; the shared, Atari and NES architecture setting also accepts `native`. Other
hardware is not qualified by the current reference results. Device 0 is the
only supported CUDA device identity.

All GPU CMake options default to `OFF`. To disable them in an existing cached
build, explicitly pass
`-DBUILD_GPU_GB=OFF -DBUILD_GPU_ATARI2600=OFF -DBUILD_GPU_NES=OFF -DBUILD_GPU_GENESIS=OFF -DBUILD_GPU_GENESIS_PROBE=OFF`.
Reconfiguring on Linux removes the disabled extensions for the current Python
from the package output directory. The shared scenario runtime stays available
while any emulator backend is enabled.
Normal imports do not load CUDA, HIP, PyTorch, or SB3.

## Batched API

Import your own legally obtained Mario, MK2 or Sonic ROM using the normal import workflow.
The GPU implementation does not download ROMs.

```python
import numpy as np
import stable_retro as retro
from stable_retro.gpu import capabilities

print(capabilities())
with retro.make_vec("Airstriker-Genesis-v0", 32, backend="cuda") as batch:
    observations, infos = batch.reset()
    actions = np.zeros((32, batch.num_buttons), dtype=np.uint8)
    actions[:, batch.buttons.index("RIGHT")] = 1
    observations, rewards, terminated, truncated, infos = batch.step(actions)
    if (terminated | truncated).any():
        batch.reset(mask=terminated | truncated)
```

One step means one emulated frame. Consoles have independent mutable state and
actions. Raw batches never auto-reset. Reset restores selected consoles and
advances their initial no-input frame, matching `RetroEnv.reset()` without
advancing their neighbors.

Select `BattleBull-GameBoy-v0` for Game Boy. Select `Pong-Atari2600-v0` or `Berzerk-Atari2600-v0` for Atari or `SuperMarioBros-Nes-v0` for NES.
For MK2, use `retro.make_vec("MortalKombatII-Genesis-v0", 32)`; the supported
Jax-vs-Baraka state is the default.
Select another bundled starting state with its name, optionally ending in
`.state`. Every console in a batch starts from the same selected state:

```python
print(retro.data.list_states("MortalKombatII-Genesis-v0"))
with retro.make_vec(
    "MortalKombatII-Genesis-v0", 32, state="LiuKangVsShaoKahn_VeryHard_15"
) as batch:
    observations, infos = batch.reset()
```

Default observations are RAM; use `obs_type=retro.Observations.IMAGE` for RGB.
`render()` also works with RAM observations. Each renderer executes on CUDA.

| Reference | RAM shape/dtype | RGB shape/dtype |
| --- | --- | --- |
| Game Boy | `(N, 24864)` uint8 | `(N, 144, 160, 3)` uint8 |
| Atari 2600 | `(N, 128)` uint8 | `(N, 210, 160, 3)` uint8 |
| NES | `(N, 2048)` uint8 | `(N, 224, 240, 3)` uint8 |
| Genesis | `(N, 65536)` uint8 | `(N, 224, 320, 3)` uint8 |

NES exposes the CPU RAM window, **not** RetroEnv's 10 KiB concatenation
including cartridge RAM. Its palette/quantization and 8-pixel overscan crop
match the CPU reference. Genesis exposes canonical big-endian RAM rather than
the CPU core's host-word byte layout; see the byte-order note below.
Genesis supports up to 4,096 consoles subject to available memory, using
approximately 1.25 MB per console before training buffers and checkpoints.
Immutable renderer lookup tables are generated from the pinned original
functions, checked against qualified values, and shared across consoles rather
than rebuilt in every instance.

Actions use each platform's existing button order. `Actions.ALL` and
`Actions.FILTERED` MultiBinary actions are supported. There is no scalar Gym
wrapper, multiplayer/peripheral, recording, audio-output, or integration-UI
support. For image training, all three backends accept
`obs_type=retro.Observations.IMAGE, image_format="gray84"`. This opt-in path
converts RGB to grayscale and area-resizes to `(N, 84, 84, 1)` uint8 on CUDA,
then downloads only that smaller image. It uses 15-bit RGB-to-gray coefficients,
float32 area weights and round-to-nearest-even output, matching the tested
OpenCV RGB-to-gray plus `INTER_AREA` pipeline. No OpenCV installation is needed
to use it. The default remains raw RGB; `render()` always returns raw RGB,
including when observations are grayscale. Frame stacking remains an SB3
vector wrapper, not part of emulator state.

JSON scenarios are compiled once and evaluated on CUDA. Supported operations
match the declarative CPU operations, reward/penalty and time semantics,
absolute/delta measurements, and nested any/all done conditions. Supported
types include signed/unsigned binary values of up to four bytes and low-nibble
decimal/packed BCD values of up to eight bytes. Pong uses the first entry in its indexed `rewards` array for player one. Genesis also validates scenario-specific action groups and
accepts the explicit no-op crop `[0, 0, 0, 0]`. MK2's action groups include START
and allow only one combat button at a time. Nonzero or malformed crops fail;
no cropping pipeline is implied. NES still rejects custom action groups.
Unsupported Lua, callbacks, overlays, data masks, and out-of-range memory fail
before console execution.

## Stock Stable-Baselines3

Install `stable-retro[gpu-training]` and a PyTorch build appropriate for your
policy device. Import the adapter only when SB3 is installed:

```python
from stable_baselines3 import PPO
from stable_retro.gpu.sb3 import GpuVecEnv

env = GpuVecEnv(
    retro.make_vec("Airstriker-Genesis-v0", 32),
    max_episode_steps=4500,
)
model = PPO("MlpPolicy", env, device="cuda")
# model.learn(...) after qualifying your ROM/state/build.
env.close()
```

For RGB use `Observations.IMAGE` and `CnnPolicy`. SB3 vector wrappers can wrap
this adapter. Arbitrary scalar wrappers and per-console attribute mutation
cannot. The adapter preserves terminal observations, masked auto-reset, and
`TimeLimit.truncated` bootstrapping metadata.

Stock SB3 receives NumPy observations and actions through its standard `VecEnv`
interface and stores rollouts on the host. PPO and A2C use their normal
training implementations.

`GpuVecEnv(batch, info_policy="full")` returns every decoded scenario variable
for every decision by default. Choose `"terminal"` if your callbacks or
`VecMonitor(info_keywords=...)` only read these values at episode boundaries.
Choose `"none"` to skip scenario info entirely. Both modes preserve the
terminal observation and timeout flag SB3 needs to bootstrap. The repeat
wrapper also reports `raw_frames` per decision. Batch users can call
`batch.step(actions, with_info=False)` and then `batch.get_infos([0, 3])` to
read just those lanes before their next step or reset. Rewards and episode
flags use one host transfer per raw frame. The scenario runtime gathers
scattered values on the device before downloading the requested rows.

`ActionRepeatVecEnv(batch, repeat=4, max_pool=True)` sums rewards and counts
time limits in raw frames. RGB max pooling takes the last two available frames
before grayscale conversion. The wrapper captures early terminal images and
scenario values for the affected lanes, then downloads surviving lanes at the
end of the repeat. The Game Boy backend can freeze finished lanes and collect
unpooled images together at the end.

To avoid downloading and preprocessing full RGB frames for a CNN:

```python
from stable_baselines3.common.vec_env import VecFrameStack

env = VecFrameStack(
    GpuVecEnv(
        retro.make_vec(
            "Airstriker-Genesis-v0",
            1024,
            obs_type=retro.Observations.IMAGE,
            image_format="gray84",
        ),
        max_episode_steps=4500,
    ),
    n_stack=4,
)
model = PPO("CnnPolicy", env, n_steps=128, batch_size=256, device="cuda")
model.learn(total_timesteps=1_000_000)
env.close()
```

The grayscale path preserves terminal observations and selective resets.
Device observations use the same selected image format and retain their output
allocation after the batch closes. Machine snapshots remain independent of
image encoding, so changing RGB/grayscale does not change emulated state.

The shared-table Genesis optimization changes its experimental native snapshot
schema. Recreate snapshots from older GPU builds; stale snapshots are rejected
before mutation. Imported CPU starting states and saved SB3 policy models are
unaffected.

Kernel launch width is selected from batch size and the GPU's multiprocessor
count. Small blocks provide more independently scheduled interpreter instruction
streams than the original fixed 32-thread blocks. The internal native
`set_execution_width()` diagnostic accepts powers of two from 1 to 128 for
profiling; it does not change emulation or snapshot semantics. Neither launch
tuning nor grayscale preprocessing changes the one-frame-per-step contract.

## Device views and snapshots

`batch.encode_actions(actions)` packs a binary `(num_envs, num_buttons)` array
into a NumPy `uint16` mask per console in **Stable Retro button order**. It
applies the configured action restrictions. On NES, A is bit 8 and B is bit 0.
The batch converts these masks to FCEUmm controller bytes internally.

`step_device()` accepts contiguous CUDA uint16/int64 masks in this same order.
You can transfer the result of `encode_actions()` to CUDA or construct the masks
directly on the device. Results contain
observations, rewards, terminated/truncated flags, and decoded info values as
borrowed views supporting the CUDA array interface and DLPack on all four
platforms, including strided NES RGB observations and boolean flags.

```python
import torch

with retro.make_vec("Airstriker-Genesis-v0", 32) as batch:
    batch.reset()
    masks = torch.full((32,), 1 << 7, dtype=torch.int64, device="cuda")
    result = batch.step_device(masks)
    # Clone borrowed buffers before storing a rollout.
    observations = torch.as_tensor(result["observations"], device="cuda").clone()
```

The initial implementation is synchronous and uses the default CUDA stream.
Views retain their owners, but **the next step/reset overwrites their contents**.
NES image views are strided to account for overscan cropping.
The array interface is writable for PyTorch interoperability; callers must not
modify borrowed storage in place. Clone it before normalization or retention.

`get_state()` returns a versioned whole-batch dictionary of metadata and named
byte arrays. Genesis also accepts checkpoints containing the earlier shaped
NumPy arrays. `set_state()` validates all fields before restoring machine and
scenario state. It rebuilds scenario values and the next frame's delta baseline
from restored RAM while preserving the saved rewards and termination flags.
Version 1 uses schema-pinned little-endian fields, replacing
pointers and callbacks with portable IDs within that backend's schema.
This is not a raw dump of live device memory or a cross-compiler format.
ROM, initial-state, scenario, platform/backend and batch
configuration must match. Only restore trusted snapshots. These are not
arbitrary CPU `.state` files or portable HIP snapshots.
Snapshots from batches with different selected starting states are rejected,
even for the same ROM, so their future resets cannot silently change behavior.

## Accuracy before training

The local RTX 4060 Ti/CUDA 12.8 NES reference run compared **every frame** of three
6,000-frame traces (run/jump, seeded independent input, and no-input) with
unchanged FCEUmm: exact CPU RAM, raw RGB, reward, done and info agreement.
The run/jump trace includes lives 2, 1, 0 and -1, including game-over termination.
Masked reset, snapshot replay and render-enabled/render-disabled diagnostic
execution have separate tests. Passing these traces does not establish general
hardware accuracy.

Sonic matched the CPU emulator over 12,220 frames, comparing all 65,536 RAM
bytes, raw RGB, rewards, termination, truncation and all 11 info variables.
The comparisons covered 300 frames from each of 17 bundled states and four
longer Green Hill traces, including game over and the transition to Act 2.
Each trace also checked two-console snapshot replay and selective resets.

Airstriker additionally passed three 1,800-frame public-API traces: pulsed
shooting with horizontal movement, independent seeded random input, and
no input. Every frame matched CPU canonical RAM, raw RGB, rewards, done and
info. The shooting trace includes positive rewards and game over. Native
tests also exercise 33 independent consoles, masked resets across a warp
boundary, and snapshot replay in a fresh Python/CUDA process.
MK2 passed three 1,000-frame public-API traces: chasing/crouching with pulsed B,
seeded random input (excluding pause), and no input. RAM, raw RGB, reward,
termination and all nine info values match every frame. The combat trace
includes damage to both fighters and round termination. Masked reset,
device-action replay and cross-ROM snapshot rejection also pass.
All 35 MK2 starting states have additional CPU comparisons with no input,
movement/combat and seeded independent controls, snapshot replay and masked
reset. The state sweep defaults to 300 frames per state; use
`STABLE_RETRO_GPU_STATE_REFERENCE_FRAMES` to request a longer sweep.
RAM/MLP and RGB/CNN SB3 rollout/update smoke checks cover the references;
these are not full training or end-to-end performance results.

```sh
scripts/test-python.sh tests/test_python/test_gpu.py

STABLE_RETRO_REQUIRE_CUDA=1 \
STABLE_RETRO_REQUIRE_REFERENCE_ROMS=1 \
STABLE_RETRO_GPU_REFERENCE_FRAMES=6000 \
scripts/test-python.sh tests/test_python/test_gpu_cuda.py

STABLE_RETRO_REQUIRE_CUDA=1 \
STABLE_RETRO_REQUIRE_REFERENCE_ROMS=1 \
STABLE_RETRO_REQUIRE_SB3=1 \
scripts/test-python.sh tests/test_python/test_gpu_genesis_integration.py

STABLE_RETRO_REQUIRE_CUDA=1 \
STABLE_RETRO_REQUIRE_REFERENCE_ROMS=1 \
STABLE_RETRO_REQUIRE_SB3=1 \
scripts/test-python.sh tests/test_python/test_gpu_mk2.py tests/test_python/test_gpu_sonic.py

STABLE_RETRO_REQUIRE_CUDA=1 \
STABLE_RETRO_REQUIRE_REFERENCE_ROMS=1 \
STABLE_RETRO_REQUIRE_SB3=1 \
scripts/test-python.sh tests/test_python/test_gpu_images.py
```

Ordinary CPU-only runs skip unavailable CUDA/reference inputs. The explicit
requirements above turn missing devices/ROMs into failures. Public CUDA
diagnostics generate an original tiny NROM in memory; no commercial ROM or
save-state bytes are added to tests. Set `STABLE_RETRO_REQUIRE_SB3=1` to require
the optional RAM/CNN PPO smoke checks rather than skip a missing SB3 install.
The image-reference tests additionally require PyTorch and OpenCV; the qualified
OpenCV version is 5.1.0. OpenCV is a test/baseline dependency, not a GPU runtime
dependency. With `STABLE_RETRO_REQUIRE_CUDA=1`, a missing image-test dependency
fails rather than skips.

Reference inputs:

| Input | Hash |
| --- | --- |
| Mario ROM SHA-1 | `ea343f4e445a9050d4b4fbac2c77d0693b1d0922` |
| Decompressed Level1-1 SHA-256 | `44d7fade12fe2540342538a28d9af65f204897d5bfc478fedc5148917624a5d7` |
| Airstriker ROM SHA-1 | `a8be7b0ca850119b167f9644e6a4a22e983d61a4` |
| Sonic ROM SHA-1 | `69e102855d4389c3fd1a8f3dc7d193f8eee5fe5b` |
| Decompressed GreenHillZone.Act1 SHA-256 | `fd74cf17e0f8b63e9b66491b2af444ce9d4fdd5803e642bdbde99cff0fd943d8` |
| Decompressed Level1 SHA-256 | `915ee3eb5efe77ff692bfafbcef642820b0de371467a26cf7981d98f5fd618d1` |
| MK2 ROM SHA-1 | `af6d2db16f2b76940ff5a9738f1e00c4e7ea485e` |
| Decompressed Level1.JaxVsBaraka SHA-256 | `11a6e7ce3b59ff6f66dcdc46ff9934235592be434d464533234a94c56d240038` |

`stable_retro/gpu/genesis_profiles.json` lists every accepted Genesis starting
state and its decompressed SHA-256. The Python loader and generated native
allowlist use that same packaged manifest; rebuild the native extension after
changing it. The state bytes themselves are not included in that manifest.

## Optimized performance

These measurements compare the preserved original GPU implementation with the
optimized build on one **RTX 4060 Ti (16 GiB)** and **Ryzen 9 7950X**, with 16
CPU cores available and one hardware thread per core. Software was Linux
x86-64, Python 3.12.3, CUDA 12.8, SB3 2.9.2, PyTorch 2.11.0+cu128, NumPy 2.5.4,
and OpenCV 5.1.0. Results are local measurements, not guarantees for other
hardware, games or training configurations.

### Full stock SB3 PPO

Each before/after pair uses the same seed, environment count, transition budget,
actions, observations and PPO settings. The baseline downloads RGB and uses
OpenCV on the CPU; the optimized run selects `image_format="gray84"`.
Rates include collection, preprocessing, resets, policy inference and optimizer
updates, excluding setup and evaluation. One transition is one emulated frame,
with no action repeat.

| Game | Environments | Transitions per run | Before steps/s | After steps/s | Speedup |
| --- | ---: | ---: | ---: | ---: | ---: |
| Airstriker | 1,024 | 2,097,152 | 2,235 | 4,035 | 1.81x |
| Mortal Kombat II (Genesis) | 2,048 | 4,194,304 | 1,696 | 2,888 | 1.70x |
| Super Mario Bros. | 1,024 | 4,718,592 | 2,921 | 5,294 | 1.81x |

Training times fell from 938 to 520 seconds for Airstriker, 2,473 to 1,452 for
MK2, and 1,615 to 891 for Mario. These are full rollout/update runs, not native
emulator timing or short PPO smoke tests.

The common configuration is `CnnPolicy`, 84x84 uint8 grayscale, four-frame
stacking, `n_steps=128`, `batch_size=256`, `n_epochs=4`, `gamma=0.99`,
`gae_lambda=0.95`, `clip_range=0.1`, `ent_coef=0.01`, and a linear learning-rate
schedule from `2.5e-4` to zero. Seed is 42, episodes are limited to 4,500 steps,
Torch uses four CPU threads, and OpenCV uses one. PPO receives the sign of the
reward; episode metrics retain the original scenario reward. Airstriker uses
filtered MultiBinary controls; MK2 uses vertical/horizontal/attack
`MultiDiscrete([3, 3, 7])` with START disabled; Mario uses vertical/horizontal/A/B
`MultiDiscrete([3, 3, 2, 2])`. All runs use the default reference starting states.
The GPU rollout sizes are 131,072 transitions for Airstriker/Mario and 262,144
for MK2.

Across **22,020,096 GPU training transitions**, every pair produced identical
final trained parameter hashes and complete episode reward/length/info
histories, excluding elapsed time. Initial parameters matched within each pair
and changed through training; all recorded training metrics were finite, and
saved checkpoints reloaded identically. Each variant completed 966 Airstriker
episodes, 3,565 MK2 rounds (1,618 wins / 1,947 losses), and 1,024 Mario episodes
(12 game overs / 1,012 time limits). This is one paired seed per game, with no
new policy-quality evaluation; it demonstrates preserved training behavior,
not improved game-playing skill.

**CPU remains competitive.** On the same 7950X, CPU emulation with worker-side
OpenCV preprocessing and a CUDA PPO policy measured 2,548 steps/s with eight
workers and 3,002 with 16 workers. Each CPU run used only 131,072 transitions
and `n_steps=128`, giving much smaller rollouts and a different update cadence
than the GPU run. This is not a matched learning-speed comparison. In
particular, the optimized MK2 GPU result does not establish superiority over
the 16-worker CPU pipeline.

### SB3 scenario info and repeated actions

The Pong and Battle Bull scripts accept `--info-policy full` (default) or
`--info-policy terminal` for CUDA training. These measurements use a CUDA CNN
policy on an RTX 4060 Ti, seed 42, four stacked gray84 frames, 128 decisions
per console per rollout and four PPO epochs. Rates include collection and
policy updates for three rollouts after one complete warm-up rollout.

| Game | Consoles | Frame repeat | Earlier full info (decisions/s) | Current full info (decisions/s) | Terminal info (decisions/s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Pong | 32 | 4 | 565 | 577 | 596 |
| Battle Bull | 32 | 12 | 198 | 203 | 208 |
| Pong | 256 | 4 | — | 2,741 | 2,827 |

The earlier 32-console runs used commit `7e4c15ac`. The measured windows
contained 12,288 decisions at 32 consoles and 98,304 at 256. Matching runs
produced identical final policy parameter hashes and episode histories.
Battle Bull finished 26 episodes including warm-up. The Pong timing runs
ended before a complete match.
These short, single-seed comparisons cover the combined changes to scenario
transfers and action repeat.

A separate four-lane Pong regression forces timeouts on raw frames one,
two and three of a four-frame decision. The adapter downloads three terminal
images, one surviving image and three reset images, for seven gray84 images
in total. The former full-batch path downloaded twenty. Terminal-only info
reads the three corresponding scenario rows.

### Sonic PPO throughput

On a Ryzen 9 7950X and RTX 4060 Ti (16 GiB), both emulator backends trained
the same stock SB3 CNN policy on the GPU. One step advances one Genesis frame.
The rates include observation preprocessing, policy inference, rollout storage
and PPO updates. Timing starts after one complete warm-up rollout and update.

| Emulator | Environments | Timed transitions | Aggregate steps/s |
| --- | ---: | ---: | ---: |
| CPU | 8 | 8,192 | 2,450 |
| CUDA | 8 | 8,192 | 225 |
| CPU | 16 | 16,384 | 3,009 |
| CUDA | 512 | 196,608 | 3,321 |
| CUDA | 1,024 | 393,216 | 3,473 |

The two eight-environment runs produced identical final policy weights.
Larger batches collected more transitions between updates. All runs started
at Green Hill Zone Act 1 with four stacked 84×84 grayscale frames, horizontal
movement and jump, and sign-clipped score rewards. PPO used 128 steps per
environment per rollout, minibatches of 256, four epochs and seed 42.

At 256 consoles, inlining the Genesis 68000 instruction fetch, word access and
address-error helpers raised stock PPO throughput from **2,804 to 2,969
steps/s** (5.9%) in back-to-back runs on the RTX 4060 Ti. Each run used
`--rollouts 3` for 98,304 timed transitions. Two further optimized runs
measured 2,957 and 2,969 steps/s. Every run produced identical trained policy
weights. A Sonic checkpoint from the previous build also reproduced the same
RAM, pixels and rewards after restore.

To reproduce the table, install the GPU training dependencies and OpenCV,
then run these commands sequentially from the repository root:

```sh
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
python -m scripts.benchmark_sonic_ppo cpu 8 --rollouts 8
python -m scripts.benchmark_sonic_ppo cuda 8 --rollouts 8
python -m scripts.benchmark_sonic_ppo cpu 16 --rollouts 8
python -m scripts.benchmark_sonic_ppo cuda 512
python -m scripts.benchmark_sonic_ppo cuda 1024
```

### Genesis audio and opcode lookup experiments

Two follow-up experiments used build `e38f4bbc` as the baseline, with 256
consoles and 98,304 timed stock PPO decisions per run on the same GPU.
Sonic used horizontal movement and jump. Airstriker used its filtered
MultiBinary controls. The FM variant advanced the sound chips
and calculated the final sample and cycle counters directly. The opcode
variant replaced the 68000 decoder's 128 KiB lookup table with a 1 KiB
index and 217 distinct 64-entry blocks (28,800 bytes total).

| Genesis build | Sonic steps/s | Airstriker steps/s |
| --- | ---: | ---: |
| Baseline | 2,985 | 3,491 |
| Direct FM calculation | 2,969 | 3,459 |
| Compact opcode table | 2,911 | 3,432 |
| Both changes | 2,970 | 3,460 |

Repeating the FM comparison with the baseline first yielded 3,003 versus
2,985 steps/s for Sonic and 3,499 versus 3,489 for Airstriker.
Every build produced the same trained weights for each game. The three
experimental builds matched CPU RAM, pixels, rewards and episode flags on
two independent 216-frame traces per game for Sonic, Airstriker and Genesis
Mortal Kombat II. Restoring a baseline checkpoint at frame 168 reproduced
the remaining 48 frames and all final machine fields.

### Collection and memory

At 1,024 environments, the same seeded legal-action traces produced the following
aggregate frame-step rates. Each value is the median of three 64-frame timed
blocks after 64 warm-up frames. Setup, resets, policies and optimizer work are
excluded. Native work includes emulation/rendering and device RAM/RGB
extraction; public RGB/gray paths additionally include action processing,
scenarios, info and observation downloads.

| Game | Native before / after | NumPy RGB before / after | Gray before / after | Gray speedup |
| --- | ---: | ---: | ---: | ---: |
| Airstriker | 7,722 / 11,942 | 6,027 / 8,439 | 3,835 / 11,626 | 3.03x |
| Mortal Kombat II (Genesis) | 3,524 / 6,335 | 3,267 / 5,179 | 2,504 / 6,194 | 2.47x |
| Super Mario Bros. | 16,191 / 33,055 | 9,309 / 13,276 | 5,720 / 29,777 | 5.21x |

Gray compares original RGB download plus CPU OpenCV preprocessing against
optimized GPU preprocessing plus the smaller download. Final RAM hashes match
the original build in every mode. These collection-only rates must not be
reported as full PPO throughput.

Adaptive launch geometry, stream-scoped synchronization where safe, cached NES
action filtering, and reusable image/staging buffers reduce execution and
collection overhead. Legacy CUDA producers without stream metadata retain a
conservative synchronization fallback. Raw RGB remains the default; the full
pipeline gains require selecting `gray84`.

Sharing immutable Genesis renderer tables reduces machine state from
1,907,624 to 1,251,240 bytes: **641 KiB per environment, or 34.4%**. All 459,776
table entries were compared exactly with the original GPU-generated tables.
With 1/32 of 1,024 consoles reset every frame, table sharing alone improved
native throughput from 5,621 to 6,589 steps/s for Airstriker and 3,431 to 3,787
for MK2. It had little effect on ordinary no-reset stepping. Host rollout
memory is essentially unchanged; this is not a 34% reduction in total training
memory. Old native Genesis GPU snapshots must be recreated as described above.

More aggressive `ptxas -O3` compilation was about 25% slower on the sampled
Genesis workloads, so `-O1` remains. No fast-math, action-repeat or emulator
accuracy shortcuts were introduced.

## Original MK2 throughput baseline

Before the launch/observation optimizations, on the RTX 4060 Ti,
`Level1.JaxVsBaraka` at 1,024 consoles measured about
**3,921 aggregate env-steps/s** for native device work, **3,821** through the
public NumPy RAM API and **3,512** through the public NumPy RGB API.
One step is one frame: native throughput is only about 3.8 frames/s per console,
with 261 ms batch latency. The device API, including scenarios but no observation
downloads, measured approximately 4,000 aggregate env-steps/s.

These short measurements include GPU rendering/extraction and use varied valid
actions, three repeats, 40 warm-up frames and 20 timed frames. Setup, resets,
warm-up, policy inference and training are excluded. NumPy rates include action
processing, scenarios, info dictionaries and observation downloads. They are
not full training rates or performance guarantees for every starting state.
Detailed batch-size results and methodology are in `cores/gpu/genesis/README.md`.

## Game Boy Battle Bull

Use `retro.make_vec("BattleBull-GameBoy-v0", 32)` after importing the matching cartridge. The qualified DMG start is `1Player.Engine.Level1`. Each of three 10,000-frame input traces matched stock Gambatte for RAM, RGB, score rewards, game variables and episode endings. The backend also supports 84 × 84 grayscale and masked resets.

On an RTX 4060 Ti, 256 CUDA consoles collected 10,027,008 PPO decisions at 4,266 decisions/s with one raw frame per decision. Only 1,507 decisions earned a reward. In eight CPU evaluation games, the trained policy averaged 112.5 points, uniform random actions averaged 1,125 and the untrained policy averaged 850. At 33 environments with 12-frame action repeat, matched end-to-end PPO runs had median rates of 2,183 decisions/s for a Ryzen 9 7950X running CPU Gambatte and 213 for CUDA emulation. Both used the same CUDA policy.

That benchmark used the earlier input-log implementation. Its 39,168 batched steps accounted for 19.125 MiB of input records in total, plus 512 bytes per reset call and allocator overhead. Current training retains no checkpoint history. On request, a snapshot stores changed pages from each console's 1 MiB arena. Capture and restore costs are bounded by batch size, independent of training duration. Earlier input-log checkpoints still restore through a one-time replay.

At 32 consoles with repeat 12 and `info_policy="terminal"`, the Game Boy
frame interpreter dominated GPU time. A native action-repeat prototype reduced
host-to-device copies from 12 to 1 per decision and device-to-host copies
from 25 to 2 in a five-decision trace with no episode endings. Stock PPO still
ran at 199 decisions/s with either repeat implementation. Raising the Game Boy
PTX assembler optimization level from `-O1` to `-O3` brought the existing
wrapper from **206 to 240 decisions/s** (16.4%) in back-to-back runs on the
RTX 4060 Ti. Those runs measured 2,470 and 2,876 raw frames/s, respectively.
An earlier optimized run measured 236 decisions/s.
Including warm-up, all variants produced 86 rewarding decisions, the same 26
episode endings and identical final policy weights. To reproduce the 12,288
timed decisions after one warm-up rollout, run
`python -m scripts.benchmark_battlebull_ppo cuda /tmp/battlebull --num-envs 32 --repeat 12 --rollouts 3 --info-policy terminal`.

A separate Battle Bull build used the CUDA device clock to time generated
functions over 300 raw frames on eight consoles. Sound-buffer filling
(`PSG::fillBuffer`) accounted for 28% of the measured cycles, tile rendering
(`doFullTilesUnrolledDmg`) for 18%, and pixel plotting (`plotPixel`) for 4%.
These percentages exclude time spent in instrumented callees. Each helper
was then force-inlined separately and benchmarked with timing instrumentation
removed. The table reports end-to-end stock PPO decisions/s at action repeat 12.

| Game Boy build | 32 consoles | 256 consoles |
| --- | ---: | ---: |
| Baseline (`e38f4bbc`) | 241.0 | 996.7 |
| Inline sound-buffer filling | 240.4 | — |
| Inline pixel plotting | 241.4 | — |
| Inline tile rendering | 242.0 | 997.3 |

Reversing the run order at 32 consoles gave 241.1 decisions/s for the baseline
and 241.6 with tile inlining. At 256 consoles the difference was 0.06% across
98,304 timed decisions per build. All builds produced identical rewards,
episode histories and trained weights at each tested batch size. The GPU
core keeps its existing compiler settings.

## Atari 2600 Pong

The Stella port runs the reference NTSC 2 KiB cartridge from its one-player `Start` state. Import the matching ROM and use `retro.make_vec("Pong-Atari2600-v0", 32)`. UP and DOWN control the paddle. Player one's point reward is the change in `score2` minus the change in `score1`. A match ends when either score reaches 21. The Berzerk joystick configuration is described below.

The host build and CUDA each matched the original Stella core for three 10,000-frame traces. The CUDA comparison covered all 128 RAM bytes, every RGB pixel, the six integration variables, both reward signs and all five match endings. Reset and scoring frames also matched OpenCV's 84 × 84 grayscale conversion. A native checkpoint saves the controller charge and key-repeat state needed to continue a held paddle input across processes. The build and reproduction commands are in `cores/gpu/atari2600/README.md`.

### Full PPO throughput

The CPU and CUDA emulators trained the same stock SB3 convolutional policy on an RTX 4060 Ti. CPU emulation used eight Stella subprocesses on a Ryzen 9 7950X. The runs used Python 3.12.3, SB3 2.9.2, PyTorch 2.11.0 with CUDA 12.8 and OpenCV 5.1.0. In the skip-1 measurements below, each decision advances one frame. The policy sees four stacked grayscale frames and chooses neutral, UP or DOWN. Rollouts use 128 decisions per environment, four optimizer epochs and minibatches of 256. Timing starts after one warm-up update and includes the next rollouts and optimizer updates.

| Emulator | Environments | Transitions per rollout | Timed transitions per run | Training steps/s |
| --- | ---: | ---: | ---: | ---: |
| CPU Stella | 8 | 1,024 | 3,072 | 2,809 |
| CUDA Stella | 8 | 1,024 | 3,072 | 563 |
| CUDA Stella | 512 | 65,536 | 9,961,472 | 5,355 |

The eight-environment figures are medians of three runs per emulator. Every run used seed 42 and produced identical final policy weights. At this batch size, CPU emulation delivered 4.99 times the training throughput of CUDA emulation.

The 512-environment run completed 10,027,008 transitions in 31 minutes 13 seconds including warm-up. It uses a larger rollout and a different optimizer cadence from the paired eight-environment runs. CPU build and regression jobs shared the host during portions of this longer run. Of 469 naturally finished matches, the policy lost all 469, with a median final score differential of −19, a best of −6, and zero time-limit truncations. The final model reloaded with identical parameters.

The final checkpoint played separate games on the original CPU Stella core. The stochastic evaluations used action-sampling seeds 1190–1197 from the same `Start` state. Each deterministic policy had one distinct trajectory. The mean differential includes the score at the time limit.

| CPU evaluation policy | Games | Wins | Losses | Time limits | Mean player score differential |
| --- | ---: | ---: | ---: | ---: | ---: |
| Random | 8 | 0 | 8 | 0 | −21 |
| Untrained stochastic | 8 | 0 | 8 | 0 | −21 |
| Final stochastic | 8 | 6 | 0 | 2 | +12.75 |
| Untrained deterministic | 1 | 0 | 1 | 0 | −21 |
| Final deterministic | 1 | 0 | 0 | 1 | +3 |

The final stochastic policy scored its first point at a median of 375 frames. Its six wins took 20,750–27,288 frames, and it led 19–9 and 17–8 at the two time limits. The deterministic policy led 3–0 at its 30,000-frame limit. CUDA replayed the first stochastic win, 21–6 in 25,946 frames, with the same stacked observations, rewards, six integration variables and end flags as CPU Stella. These results describe one training seed and one initial game state.

Each native Atari console has 102,884 bytes of mutable machine state. A batch shares 228,044 bytes of TIA tables. RGB/RAM output arrays, the device-side scenario and the PPO rollout buffers use additional memory. In separate eight-environment runs with eight timed updates, sampled host proportional set size across trainer and workers peaked at 2.12 GiB for CPU emulation and 1.77 GiB for CUDA. Sampled per-process GPU memory peaked at 368 and 370 MiB respectively. The 512-environment trainer reached a 5.23 GiB host RSS high-water mark. GPU samples taken every 15 seconds during the latter part of that run peaked at 520 MiB and can miss transient allocations.

### Pong with frame skip 4

Use the optional SB3 adapter to repeat each action up to four times. It sums rewards, max-pools the last two available RGB frames before grayscale conversion, and stops counting frames at the episode boundary. The episode limit is measured in raw frames. The training and evaluation scripts share these settings through the saved benchmark report. For repeats of three or more, the CUDA adapter defers rendering frames that cannot contribute to the final observation. If a lane ends early and needs a skipped frame, the adapter replays the machine from a device-side copy of the repeat start. The copy uses about 100 KiB per environment and is allocated on the first eligible decision. Set `defer_raster=False` on `AtariFrameSkipVecEnv` to render every frame.

```python
import stable_retro as retro
from stable_retro.gpu.atari_wrappers import AtariFrameSkipVecEnv

batch = retro.make_vec("Pong-Atari2600-v0", 32, obs_type=retro.Observations.IMAGE, image_format="gray84")
env = AtariFrameSkipVecEnv(batch, frame_skip=4, max_episode_steps=30_000)
```

On the same RTX 4060 Ti, the 512-environment qualification run reached 3,498 PPO decisions/s and 13,989 raw frames/s. It completed 10,222,508 raw frames in 12 minutes 11 seconds. With eight environments, the medians across three runs were 2,304 decisions/s for CPU emulation and 157 for CUDA. All rates include PPO updates. At frame skip 4 the trained stochastic policy won all eight CPU evaluation matches with a mean score differential of +17.625. The deterministic policy won 21–1. Training used seed 42 and the same starting state as skip 1.

## Atari 2600 Berzerk

After importing the matching ROM, use `retro.make_vec("Berzerk-Atari2600-v0", 32)`. The 4 KiB cartridge uses the left joystick and fire button. The scenario rewards increases in score and ends when the player loses the final life. The original CPU core, the host adaptation and CUDA agreed on all 9,000 raw frames across three input traces with seven game overs.

The 512-environment CUDA qualification run used 18 joystick/fire actions, one raw frame per decision, and the same PPO settings as Pong. It completed 1,048,576 decisions, averaged 5,214 training steps/s after warm-up, and finished 515 games. In eight CPU evaluation games from the same start state, the stochastic policy averaged 481.25 points and random actions averaged 216.25. The deterministic policy scored 150 in one game.

## Genesis scope and AMD handoff

Genesis uses a pinned, separately generated CUDA adaptation of the existing
CPU core; the CPU source is unchanged. Its action compiler matches the CPU
filter for all 4,096 input masks for both platform-default and MK2 scenario
groups. MK2's 3 MiB cartridge retains ROM rather than fallback SRAM above 2 MiB;
its controller profile includes the ROM's six-button declaration, without
changing imported game settings. Sound chips and their timing remain active,
but PCM output/resampling is not implemented. General address-error behavior
is not qualified; the reference core's disabled-address-error behavior is
preserved bytewise. Z80 prefix chains longer than 32 report an explicit fault.

Genesis device RAM uses canonical big-endian address order. The existing CPU
core exposes host-word-order RAM through `get_ram()`: on little-endian hosts,
swap each pair of bytes before a RAM comparison. Typed `info` values remain
unchanged. Do not interpret unconverted CPU RAM as canonical GPU memory or
assume a RAM policy trained on the CPU layout can consume it unchanged.

The normal optional Genesis build includes its instruction diagnostics. The
legacy explicit diagnostic target remains available:

```sh
cmake -DBUILD_GPU_GENESIS_PROBE=ON -DSTABLE_RETRO_GENESIS_CUDA_ARCH=89 .
cmake --build . --target stable_retro_genesis_cuda_probe
TMPDIR="$PWD/cores/gpu/genesis/build" \
scripts/test-python.sh tests/test_python/test_gpu_genesis_cpu.py -q
```

With only `BUILD_GPU_GENESIS_PROBE=ON`, that target is excluded from ordinary
builds. `BUILD_GPU_GENESIS=ON` includes the full module and shared CUDA scenario
runtime in normal package builds. See `cores/gpu/genesis/README.md` for source
pinning, generation, checkpoint schema and differential evidence.

`capabilities()["hip"]["implemented"]` is false. Selecting `backend="hip"` or
`"amd"` fails explicitly without a ROCm dependency or CUDA/CPU fallback.
The reusable declarative program is in `src/gpu/scenario.h`; its array
compiler/validation is in `stable_retro/gpu/scenario.py`. A future backend must
own per-console buffers, preserve reset/scenario/action semantics, export
correct stream/lifetime-aware views, and pass the same reference gates.
`scenario_cuda.cu` and the CUDA-specific emulator execution still require a real
HIP port; a stub is not proof of portability.

The NES backend is a CUDA adaptation of Stable Retro's existing FCEUmm core,
not a from-scratch emulator and not a NeSLE derivative. It preserves the
6502, scanline PPU, palette, controller and APU/DMC timing logic, while making
mutable state and callbacks independent per console. PCM output is disabled.
The unmodified CPU core remains the reference. See `cores/gpu/nes/README.md`
for source pinning and the host-buildable adaptation.

FCEUmm retains its GPL-2.0-or-later notices and corresponding-source
requirements. Old NeSLE-native GPU snapshots are incompatible; start from the
qualified FCEU `Level1-1` state or capture a new FCEUmm GPU snapshot.
The Genesis derivative retains its existing non-commercial component licenses.
GPU binary releases must include their notices and required corresponding
source. GPU preprocessing and the paired performance runs above are complete.
Release GPU CI, additional hardware/seeds, training-quality tuning and a fully
device-resident trainer remain separate roadmap work. Additional Atari cartridges and Game Boy Color are future work. HIP remains a stub.
