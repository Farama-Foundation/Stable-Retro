# Experimental GPU emulation

`stable_retro.make_vec()` runs a batch of consoles on an NVIDIA GPU. It checks
the ROM and starting state against the selected backend’s supported profiles.
`stable_retro.make()` uses the CPU emulator.

| Backend                                     | Games and starting states                                                                     |
|---------------------------------------------|-----------------------------------------------------------------------------------------------|
| [Atari 2600 (Stella)](gpu/atari2600.md)     | Pong and Berzerk, both from `Start`                                                           |
| [Game Boy (Gambatte)](gpu/gameboy.md)       | Battle Bull from `1Player.Engine.Level1`                                                      |
| [NES (FCEUmm)](gpu/nes.md)                  | Super Mario Bros. from `Level1-1`                                                             |
| [Genesis (Genesis Plus GX)](gpu/genesis.md) | Airstriker from `Level1`, all 35 Mortal Kombat II states and all 17 Sonic the Hedgehog states |

## Source layout

| Directory                                                                       | Responsibility                                                                                                       |
|---------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------|
| `cores/atari2600/`, `cores/gb/`, `cores/nes/`, `cores/genesis/`                 | Unmodified vendored CPU/libretro cores                                                                               |
| `cores/gpu/atari2600/`, `cores/gpu/gb/`, `cores/gpu/nes/`, `cores/gpu/genesis/` | Maintained per-platform generators, pinned source hashes, machine implementations, snapshot codecs and license notes |
| `cores/gpu/common/`                                                             | Shared build-time declaration, callback and snapshot-code generation                                                 |
| `src/gpu/`                                                                      | Shared runtime infrastructure, scenarios, image preprocessing and launch helpers                                     |
| `stable_retro/gpu/`                                                             | Python batch API and stock SB3 adapter                                                                               |

## Build

The CUDA backends are optional source-build targets. They require Linux, CMake
3.24 or later and CUDA Toolkit 12 or later. NES and Genesis require x86-64.
From the repository root, enable the cores you want in `CMAKE_ARGS`. For example,
this builds Genesis for a GPU with compute capability 8.9:

```sh
CMAKE_ARGS="-DBUILD_GPU_GENESIS=ON -DSTABLE_RETRO_GENESIS_CUDA_ARCH=89" python -m pip install -e .
```

The other targets are `BUILD_GPU_ATARI2600`, `BUILD_GPU_GB` and `BUILD_GPU_NES`.
Set `CUDACXX` to the path to `nvcc` if CMake cannot find it. The shared runtime,
Atari, Game Boy and NES use `STABLE_RETRO_CUDA_ARCHITECTURES`, which defaults to
`native`. Genesis takes a numeric architecture. Game Boy also requires WASI SDK
and wasm2c at build time. [Game Boy build instructions](gpu/gameboy.md)

Restart Python after rebuilding an extension. To check which cores the process
can load, import `capabilities` from `stable_retro.gpu` and inspect
`capabilities()["cuda"]["platforms"]`.
The backends use CUDA device 0. To disable a core in a cached build, pass its
CMake option again with `=OFF`.

## Batched API

Airstriker is bundled. For the other games, [import the matching ROM](getting_started.md#importing-roms)
before creating a batch.

```python
import numpy as np
import stable_retro as retro

with retro.make_vec("Airstriker-Genesis-v0", 32) as batch:
    observations, infos = batch.reset()
    actions = np.zeros((batch.num_envs, batch.num_buttons), dtype=np.uint8)
    actions[:, batch.buttons.index("RIGHT")] = 1
    observations, rewards, terminated, truncated, infos = batch.step(actions)
    if (terminated | truncated).any():
        batch.reset(mask=terminated | truncated)
```

Each row controls one console. `step()` advances one frame. Call `reset()` at
the start, then pass a mask to reset only the consoles whose episodes ended.
A reset loads the starting state and advances one frame with no buttons held.
To choose a different supported start, pass its name as `state=` to `make_vec()`.
All consoles in a batch start from that state.

Actions use the platform’s button order and support `retro.Actions.ALL` and
`retro.Actions.FILTERED`. Rewards and episode endings come from the game’s
JSON scenario. Games that require Lua scenarios use the CPU backend.
To read scenario variables for just a few consoles, call
`batch.step(actions, with_info=False)`, then `batch.get_infos([0, 3])`
before the next step or reset.

Observations are RAM by default. For raw RGB, use `obs_type=retro.Observations.IMAGE`.
Adding `image_format="gray84"` returns grayscale images of shape
`(N, 84, 84, 1)`. The GPU converts and resizes the frames. `render()` returns
raw RGB in either mode. All entries below are `uint8`, and `N` is the number
of consoles.

| Backend    | RAM shape    | Raw RGB shape      |
|------------|--------------|--------------------|
| Atari 2600 | `(N, 128)`   | `(N, 210, 160, 3)` |
| Game Boy   | `(N, 24864)` | `(N, 144, 160, 3)` |
| NES        | `(N, 2048)`  | `(N, 224, 240, 3)` |
| Genesis    | `(N, 65536)` | `(N, 224, 320, 3)` |

NES exposes the 2 KiB CPU RAM window. Genesis exposes work RAM in big-endian
bus order. The CPU core exposes those words in host byte order.
[Comparing Genesis RAM](gpu/genesis.md)

## Stock Stable-Baselines3

Use `python -m pip install -e '.[gpu-training]'` in the build command above
to install Stable-Baselines3. Wrap the batch in `GpuVecEnv` to train with
SB3’s NumPy `VecEnv` interface. The emulator runs on CUDA independently of
the policy device.

```python
import stable_retro as retro
from stable_baselines3 import PPO
from stable_retro.gpu.sb3 import GpuVecEnv

with retro.make_vec("Airstriker-Genesis-v0", 32) as batch:
    env = GpuVecEnv(batch, max_episode_steps=4500)
    model = PPO("MlpPolicy", env, n_steps=32, batch_size=64, device="cpu")
    model.learn(total_timesteps=1024)
```

The adapter resets finished consoles and supplies `terminal_observation` and
`TimeLimit.truncated` to SB3. By default, `info_policy="full"` returns scenario
variables on each step. Use `"terminal"` to read them at episode boundaries or
`"none"` to omit them. For image policies, use `CnnPolicy` and wrap the adapter
in SB3’s `VecFrameStack` if you need frame stacking.

`ActionRepeatVecEnv(batch, repeat=4, max_pool=True)` sums rewards over repeated
frames and counts episode limits in raw frames. For image observations, max
pooling uses the last two available RGB frames before grayscale conversion.

## Device views and snapshots

`batch.encode_actions(actions)` packs a binary action row into one `uint16` mask
per console in Stable Retro button order. `step_device()` accepts contiguous
CUDA `uint16` or `int64` masks and returns device views of the observations,
rewards, episode flags and scenario values. The views support DLPack and the
CUDA array interface. Stepping is synchronous on the default CUDA stream.
A step or reset can overwrite the buffers. Copy a view before storing it in
a rollout or modifying it in place.

```python
import stable_retro as retro
import torch

with retro.make_vec("Airstriker-Genesis-v0", 32) as batch:
    batch.reset()
    masks = torch.zeros(batch.num_envs, dtype=torch.int64, device="cuda")
    frame = batch.step_device(masks)
    observations = torch.as_tensor(frame["observations"], device="cuda").clone()
```

`batch.get_state()` captures the entire batch, including scenario state.
Use `batch.set_state(checkpoint)` to restore it into a batch with the same
backend, ROM, starting state, scenario, batch size and compatible snapshot
format. Only load checkpoints from a trusted source.

## Reference tests

Each backend guide lists a test command for its games. To run the full GPU
suite from a checkout, build all four backends, import the supported ROMs and
install the test dependencies, including SB3, PyTorch and OpenCV. The flags
below make missing CUDA, ROM or SB3 support a test failure.

```sh
STABLE_RETRO_REQUIRE_CUDA=1 STABLE_RETRO_REQUIRE_REFERENCE_ROMS=1 STABLE_RETRO_REQUIRE_SB3=1 \
  scripts/test-python.sh -q tests/test_python/test_gpu*.py
```
