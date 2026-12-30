# Atari 2600 (Stella)

The CUDA port runs two NTSC cartridges from their one-player `Start` states.
Import the matching ROM before calling `stable_retro.make_vec()`. [Importing ROMs](../getting_started.md#importing-roms)

| Game ID                                    | Controls                             | End of episode           |
|--------------------------------------------|--------------------------------------|--------------------------|
| `Pong-Atari2600-v0` (2 KiB Video Olympics) | `UP` and `DOWN` move the left paddle | Either player reaches 21 |
| `Berzerk-Atari2600-v0` (4 KiB)             | Left joystick and fire               | The last life is lost    |

Build Stella from the repository root with the [CUDA build prerequisites](../gpu_emulation.md#build) installed.

```sh
CMAKE_ARGS="-DBUILD_GPU_ATARI2600=ON" python -m pip install -e .
```

Set `UP` in each row to hold the paddle up for one frame on all eight consoles.

```python
import numpy as np
import stable_retro as retro

with retro.make_vec("Pong-Atari2600-v0", 8) as batch:
    batch.reset()
    buttons = np.zeros((batch.num_envs, batch.num_buttons), dtype=np.uint8)
    buttons[:, batch.buttons.index("UP")] = 1
    ram, rewards, terminated, truncated, infos = batch.step(buttons)
```

Each row of `ram` contains the 128 RIOT bytes at `0x80–0xff`. Raw video is
`(210, 160, 3)` per console. A Pong checkpoint captures the paddle charge and
how long a direction has been held, both of which affect where the paddle moves
on the next frame.

For action repeat with SB3, create a `gray84` image batch and wrap it in
`AtariFrameSkipVecEnv(batch, frame_skip=4)` from `stable_retro.gpu.atari_wrappers`.
The wrapper sums rewards over the repeated frames and max-pools the last two
available images. Episode limits count raw frames.

## Compare frames with Stella

With both ROMs, pytest and OpenCV installed, run the frame comparisons from
the repository root. They check RAM, pixels, rewards and episode endings
against CPU Stella.

```sh
STABLE_RETRO_REQUIRE_CUDA=1 STABLE_RETRO_REQUIRE_REFERENCE_ROMS=1 \
  scripts/test-python.sh -q tests/test_python/test_gpu_atari2600.py -k frame_parity
```
