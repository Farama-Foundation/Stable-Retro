# Controllers

Stable Retro supports one to four player input channels. The default is one
player, and omitting `controller_devices` preserves the emulator core’s default
controller setup. Increasing `players` changes the action space; it does not
automatically enable a console’s multitap or other adapter.

## Selecting controller devices

Use `controller_devices` to map zero-based physical connector numbers to
core-advertised device IDs:

```python
import stable_retro as retro

env = retro.make(
    "NHL94-Genesis-v0",
    players=4,
    controller_devices={0: 1025},
)
try:
    print(env.em.controller_devices)
    observation, info = env.reset()
    observation, reward, terminated, truncated, info = env.step(
        env.action_space.sample(),
    )
finally:
    env.close()
```

For the Genesis core, device `1025` is the three-button EA 4-Way Play adapter.
The core advertises two physical connectors; selecting this adapter on connector
0 enables four input channels across both connectors. The game and selected
savestate must also support the adapter and the desired multiplayer mode.
Device IDs and available adapters are core-specific.

`env.em.controller_devices` returns a list of dictionaries, one per advertised
connector, mapping device IDs to descriptions. The low-level method
`env.em.set_controller_port_device(port, device)` rejects invalid connectors and
devices that the core does not advertise. For a core without controller
metadata, only the standard joypad (`1`) and disconnected (`0`) devices can be
selected.

The `controller_devices` constructor argument configures devices after loading
the ROM and before restoring the starting state. Changing a device resets its
protocol state, so do not repeat device setup after restoring a gameplay
snapshot. The Genesis core preserves its chosen adapter across reset and state
restore, while restoring the saved console I/O state separately. A savestate
made without an adapter may require game-specific initialization of its
controller-polling registers; enabling the adapter alone cannot repair it.

## Player inputs and rewards

`players` must be an integer from `1` through `RetroEmulator.max_players`
(currently `4`). Player input channels are zero-based and distinct from physical
connectors.

The default `MultiBinary` action space has `env.num_buttons * players` entries,
grouped by player: all player 1 buttons, then all player 2 buttons, and so on.
`Actions.DISCRETE` and `Actions.MULTI_DISCRETE` also scale with the player count.
The low-level `env.em.set_button_mask(mask, player)` sets one input channel,
not a physical connector. Unused channels should remain neutral.

The Gymnasium reset and step return formats are unchanged. Rewards remain
scalar by default, including in multiplayer environments. Setting
`env.multi_rewards = True` returns a reward per player, using the integration’s
configured rewards.

Native input callbacks support individual joypad buttons, packed joypad
bitmasks and experimental stick axes. Unsupported device types, indices,
channels and buttons return neutral input. Python button masks must be
contiguous one-dimensional vectors with at most 16 buttons. Omitted buttons
are released.

<a id="experimental-analog"></a>

## Experimental analog sticks

#### WARNING
Analog input is **experimental** and off by default. The API and mappings may
change. A valid action can have no effect if a game ignores the stick or uses
a different controller layout. Verify your game, starting state and core
before training or collecting data. Stable Retro raises an error if you
request BK2 recording because its recorder would drop the stick inputs.

Pass `analog=True` to `stable_retro.make` to enable sticks. This emits a warning
at construction. Leave the option out to keep the original action space.
Use the default controller or select the standard joypad (device `1`).
Analog mode rejects other devices, including the N64 mouse, on active ports.

| Core                | Stick rows per player              | What the core does                                                                                            |
|---------------------|------------------------------------|---------------------------------------------------------------------------------------------------------------|
| Parallel N64        | 1 by default, 2 with `Actions.ALL` | Row 0 controls the N64 stick. The default core mapping turns row 1 into digital C-buttons beyond half travel. |
| Flycast (Dreamcast) | 1                                  | Row 0 controls the standard Dreamcast stick. Analog triggers are outside this API.                            |

The action space is a Gymnasium `Dict`. The `buttons` entry keeps the space
selected by `use_restricted_actions`. On N64, `FILTERED`, `DISCRETE` and
`MULTI_DISCRETE` omit the right stick because the core generates C-button
presses after Stable Retro filters the buttons. Use
`use_restricted_actions=retro.Actions.ALL` only if you want raw buttons and
the second stick. Game-specific mappings can differ. In the default N64
mapping, the digital slots labeled `C-UP` and `C-RIGHT` require `C-MODE`
to be held, which the default filter excludes.

The `sticks` entry is a `float32` array of shape
`(players * env.num_sticks, 2)`. Each row holds an `(x, y)` pair in
`[-1, 1]`. Zero centers the stick, positive X moves right and positive Y moves
down. All of player 0’s rows come first, then player 1’s, and so on.
PettingZoo accepts one player’s rows per agent. All rows are checked before
any stick changes. List inputs are converted to `float32` after validation.

### Check your controls before training

Start from a state where the game accepts movement. Compare a neutral input
with half and full travel on each axis. Check the screen or a known RAM
variable for direction, magnitude and release. Then try a button at the same
time. Cores can apply dead zones, and some games only respond to the D-pad.
Check the digital controls too, especially the Dreamcast mapping below.

```python
import time

import numpy as np
import stable_retro as retro

# Experimental. Replace the game with the integration you plan to train on.
with retro.make("MortalKombatTrilogy-N64-v0", analog=True) as env:
    env.reset()
    buttons = np.zeros(env.num_buttons, dtype=np.int8)
    sticks = np.zeros((env.num_sticks, 2), dtype=np.float32)
    action = {"buttons": buttons, "sticks": sticks}
    for axis in (0, 1):
        for value in (0.0, 0.5, 1.0, 0.0, -0.5, -1.0, 0.0):
            sticks[0, axis] = value
            print("Left stick", sticks[0])
            env.advance_frames(10, action)
            time.sleep(0.5)
```

`step(action)` applies both entries together. `advance_frames(count, action)`
holds them for the entire advance. `reset()` and `advance_frames(count)`
release buttons and center the sticks. `action_to_array()` and
`get_action_meaning()` report only the digital inputs. They cannot show
C-buttons generated by the N64 core from stick movement.

### Dreamcast button labels

#### WARNING
The existing Dreamcast button labels differ from the standard Flycast
controller mapping. The button order is preserved for compatibility with
existing policies. Check the actual inputs before assigning actions or
interpreting `get_action_meaning()`.

The table shows the effect of each zero-based index when sent to the bundled
Flycast core with the standard controller. Filtering uses the labels in
`env.buttons`. The unlabeled trigger slots require `Actions.ALL` and produce
full presses only.

|   Index | `env.buttons` label   | Standard Flycast input   |
|---------|-----------------------|--------------------------|
|       0 | A                     | A                        |
|       1 | B                     | X                        |
|       2 | X                     | None                     |
|       3 | Y                     | Start                    |
|       4 | START                 | D-pad Up                 |
|       5 | DPAD_UP               | D-pad Down               |
|       6 | DPAD_DOWN             | D-pad Left               |
|       7 | DPAD_LEFT             | D-pad Right              |
|       8 | DPAD_RIGHT            | B                        |
|       9 | L                     | Y                        |
|      10 | R                     | None                     |
|      11 | Unlabeled             | None                     |
|      12 | Unlabeled             | Left trigger             |
|      13 | Unlabeled             | Right trigger            |

### Experimental flat actions for Stable-Baselines3

Stable-Baselines3 PPO accepts a flat `Box` action space. Wrap an environment
using `Actions.FILTERED` (the default) or `Actions.ALL` before creating the
model.

```python
import stable_retro as retro
from stable_retro.wrappers import FlatAnalogActions

with FlatAnalogActions(retro.make("MortalKombatTrilogy-N64-v0", analog=True)) as env:
    env.reset()
    print(env.action_space)
    env.step(env.action_space.sample())
```

The flat `float32` vector contains all players’ button values followed by
all stick pairs in row order. Every value is in `[-1, 1]`. Values above zero
request a button press. Stick axes remain continuous.

#### WARNING
`Actions.FILTERED` drops an entire button group when the requested combination
is invalid. For example, the default N64 group allows at most one of A, B,
Z, L, R, C-Up, C-Right and Start. With independent, equally likely positive
and negative values, only 8 of the 256 sign patterns request exactly one
button. The other 248 yield **no press in that group**. This example assumes
uniform signs. A trained policy or a custom scenario can behave differently.

Before a long PPO run, compare `env.action(action)["buttons"]` with
`env.unwrapped.get_action_meaning(env.action(action))` over a short rollout.
If very few presses survive, consider fewer mutually exclusive buttons per
group in the scenario, or a policy that selects one option per group using the
original `Dict` space with `Actions.MULTI_DISCRETE`. Record the wrapper,
scenario and button mode alongside your model.

### Low-level stick input

At the low level, the experimental method
`env.em.set_analog_stick(x, y, stick=0, player=0)` holds a normalized pair
until the next update. Stick 0 is left and stick 1 is right. The binding
rejects calls in digital environments and rejects players and sticks outside
the environment’s action space. Environment steps replace the held values.
A standalone `retro.RetroEmulator` has no environment restrictions. It cannot
check whether a game reads a given input or record sticks in a BK2 movie.

## Movies and replay

BK2 movies support one to four players. Movie reads and writes reject player
indices outside the movie’s player count and button indices outside `0` through
`15`.

BK2 files do not encode controller-device configuration. Record that
configuration separately and pass the same `controller_devices` mapping when
creating the replay environment, before restoring the movie state. Match
`players` to `movie.players`; specifying four players alone does not select an
adapter. See [Python API](python.md) for recording and playback examples.

## Regression tests

Controller tests use homebrew programs and run without commercial ROMs.

```shell
python -m pytest tests/test_python/test_controllers.py tests/test_python/test_n64_runtime.py
```

They cover device metadata and validation, input bounds, four-player movies,
and environment contracts. Native callback coverage is included in
`EmulatorTest.ControllerInputBoundsAndBitmasks` and `EmulatorTest.AnalogSticks`.
When Parallel N64 is installed, a small homebrew program also checks the
controller reply in emulated RAM. These tests cannot establish that a specific
game responds to the stick.
