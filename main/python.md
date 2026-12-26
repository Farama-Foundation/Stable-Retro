# Python API

## RetroEnv

The Python API consists primarily of [`stable_retro.make()`](#stable_retro.make), [`stable_retro.RetroEnv`](#stable_retro.RetroEnv), and a few enums.  The main function most users will want is [`stable_retro.make()`](#stable_retro.make).

### stable_retro.make(game, state=State.DEFAULT, inttype=stable_retro.data.Integrations.DEFAULT, \*\*kwargs)

Create and return a `RetroEnv` for the requested game and options.

The `analog=True` option for N64 and Dreamcast is experimental. Verify
controls before training. BK2 recording is unavailable with this option.

### *class* stable_retro.RetroEnv(game, state=retro.State.DEFAULT, scenario=None, info=None, use_restricted_actions=retro.Actions.FILTERED, record=False, players=1, inttype=retro.data.Integrations.STABLE, obs_type=retro.Observations.IMAGE, render_mode='human', controller_devices=None, , analog=False)

Gym Retro environment class

Provides a Gym interface to classic video games.

The experimental `analog=True` option adds normalized stick axes on
N64 and Dreamcast using the standard joypad. Only Actions.ALL exposes
N64’s right stick, which can trigger C-buttons. Verify the controls in
your game before training, especially the Dreamcast button labels.
BK2 recording is unavailable with analog input.

Initialize a Retro environment for a specific game/state configuration.

If you want to specify either the default state named in the game integration’s `metadata.json` or specify that you want to start from the initial power on state of the console, you can use the [`stable_retro.State`](#stable_retro.State) enum:

### *class* stable_retro.State(\*values)

Special values for setting the restart state of the environment.  You can
also specify a string that is the name of the `.state` file

#### DEFAULT *= -1*

Start the game at the default savestate from `metadata.json`

#### NONE *= 0*

Start the game at the power on screen for the emulator

## Actions

There are a few possible action spaces included with [`stable_retro.RetroEnv`](#stable_retro.RetroEnv):

### *class* stable_retro.Actions(\*values)

Different settings for the action space of the environment

#### ALL *= 0*

MultiBinary action space with no filtered actions

#### DISCRETE *= 2*

Discrete action space for filtered actions

#### MULTI_DISCRETE *= 3*

MultiDiscete action space for filtered actions

To change which buttons the agent can press, see [Filtered Actions (actions in scenario.json)](integration.md#filtered-actions).

N64 and Dreamcast have **experimental** stick support. Passing `analog=True`
changes the action space to a `Dict` and disables BK2 recording. Use the
standard joypad. N64 exposes the right stick only with `Actions.ALL`.
Check the controls in your game before training. See [Experimental analog sticks](controllers.md#experimental-analog)
for the axis layout, Dreamcast button mapping and limitations of the flat
`Box` wrapper for Stable-Baselines3 PPO.

You can also limit the action space in Python. For example, Sonic has 126 actions with `stable_retro.Actions.DISCRETE`. The wrapper in [discretizer.py](https://github.com/Farama-Foundation/Stable-Retro/blob/main/stable_retro/examples/discretizer.py) gives the agent just seven button combinations.

## Observations

The default observations are RGB images of the game, but you can view RAM values instead (often much smaller than the RGB images and also your agent can observe the game state more directly).  If you want variable values, any variables defined in `data.json` will appear in the `info` dict after each step.

### *class* stable_retro.Observations(\*values)

Different settings for the observation space of the environment

#### IMAGE *= 0*

Use RGB image observations

#### RAM *= 1*

Use RAM observations where you can see the memory of the game instead of the screen

### Skipping video and audio

Agents that only read RAM (or look at a few frames) do not need the emulator to draw
every frame. `env.unwrapped.em.set_av_enable(video=..., audio=...)` answers libretro’s
`RETRO_ENVIRONMENT_GET_AUDIO_VIDEO_ENABLE` request, which lets cores that support it skip
rendering and audio output. The emulated game is unchanged: the same inputs give the same
RAM on every frame, and savestates behave as before.

```python
env = stable_retro.make(game=..., obs_type=stable_retro.Observations.RAM)
env.reset()
env.unwrapped.em.set_av_enable(video=False, audio=False)
...
env.unwrapped.em.reset_av_enable()  # Restore the default behavior.
env.step(action)  # Draw a new frame before reading the screen.
```

When a core skips rendering, `get_screen()` and image observations return the last
frame drawn. If you disable video before the first frame is available, `get_screen()`
raises `RuntimeError` without advancing the game. Re-enable video and step once before
reading the screen.

The setting is per emulator. By default the request is left unanswered, so existing
code behaves as before. FBNeo is currently the only bundled core that reads the request.

## Skipping non-gameplay frames

After reset, `env.advance_frames(count=1, action=None)` runs a positive integer
number of emulator frames and returns the final image or RAM observation. All
players release their buttons by default. Pass an action from the environment’s
action space to hold it for the entire advance. Movies record every input frame,
and human rendering displays the final frame.

The scenario clock, reward totals, and termination state stay at their last
evaluated values during the skip. The next `step()` measures RAM deltas from
the final skipped frame. Lua reward and done callbacks resume on that step,
so any history they maintain still reflects their previous call.

For a known-length sequence, call `env.advance_frames(60)` to skip 60 frames.
For a variable-length sequence, wrap the base `RetroEnv` directly, before any
observation or action wrappers. This example assumes the game integration
defines an `in_cutscene` RAM variable in `data.json`.

```python
import gymnasium as gym


class SkipCutscene(gym.Wrapper):
    def step(self, action):
        obs, reward, terminated, truncated, info = self.env.step(action)
        if terminated or truncated or not info["in_cutscene"]:
            return obs, reward, terminated, truncated, info

        for _ in range(3600):
            obs = self.env.advance_frames()
            if not self.env.data["in_cutscene"]:
                info.update(self.env.data.lookup_all())
                return obs, reward, terminated, truncated, info
        raise RuntimeError("Cutscene exceeded the 3600-frame limit")
```

## Multiplayer Environments

A small number of games support multiplayer. To use this feature, pass
`players=<n>` (one to four) to [`stable_retro.RetroEnv`](#stable_retro.RetroEnv). Games requiring a
multitap or other adapter also need an explicit `controller_devices` mapping;
see [Controllers](controllers.md). Here is an example random agent that controls both
paddles in `Pong-Atari2600`:

```default
import stable_retro as retro


def main():
    env = retro.make(game="Pong-Atari2600", players=2)
    env.reset()
    while True:
        # action_space will by MultiBinary(16) now instead of MultiBinary(8)
        # the bottom half of the actions will be for player 1 and the top half for player 2
        obs, rew, terminated, truncated, info = env.step(env.action_space.sample())
        # rew will be a list of [player_1_rew, player_2_rew]
        # done and info will remain the same
        env.render()
        if terminated or truncated:
            env.reset()
    env.close()


if __name__ == "__main__":
    main()
```

### PettingZoo

For simultaneous multiplayer with a separate agent controlling each player,
install `stable-retro[pettingzoo]` and import `stable_retro.pettingzoo` to
register the environment. Create it with `pettingzoo.make` using the Parallel
API. If you previously called `RetroParallelEnv` directly, pass the same
options to `pettingzoo.make` with `game` as a keyword argument.

```python
import pettingzoo
import stable_retro.pettingzoo

env = pettingzoo.make(
    "parallel", "stable-retro/Retro-v0", game="Pong-Atari2600-v0", players=2
)
try:
    observations, infos = env.reset()
    while env.agents:
        actions = {agent: env.action_space(agent).sample() for agent in env.agents}
        observations, rewards, terminations, truncations, infos = env.step(actions)
finally:
    env.close()
```

Agent IDs (`player_0` through `player_3`) follow controller input order. Each
agent gets its own action space. Use `use_restricted_actions` to select any of
the Stable Retro action modes. In the scenario, `rewards[i]` defines the reward
for `player_i`. A scenario with only `reward` gives the other players zero.

For split-screen games, set `crops` in the scenario to one `[x, y, width, height]`
rectangle per player, in controller order. Each agent’s image observation has a
fixed shape. If the core switches video modes, the adapter resizes the visible
crop with nearest-neighbor sampling. A crop entirely outside the frame returns
a black image. RAM observations reflect shared game memory.

A game-over ends the episode for all agents. Pass `max_cycles` to set an
optional episode limit in emulator frames. Reset restores the selected
savestate. When no savestate is configured, reset starts the game from power-on.

Import the game’s ROM as usual. Choose a multiplayer savestate, scenario, and
controller adapter when the game requires them; increasing `players` does not
enable multiplayer in the game itself. This integration does not change
`stable_retro.make()` or its Gymnasium return values.

## Replay files

Stable Retro records an initial game state and a series of controller inputs
in a compact [.bk2](https://tasvideos.org/Bizhawk/BK2Format.html) file.
It also stores one byte per input frame in `StableRetro/FrameAdvance.bin`.
A value of `1` marks a frame recorded by `advance_frames()`. The playback tool
and integration UI pause scenario evaluation on these frames. A value of
`0` marks a normal frame. Movies without this entry evaluate the scenario
on every frame. Playback reports an error if the entry has an invalid value
or its length differs from the input log. Other BK2 readers can still read
the standard input log, but may ignore the pause markers.

In addition, if you wish to use the stored button presses for training, they may be useful.  For example, there are [replay files for each Sonic The Hedgehog level](https://github.com/openai/retro-movies) that were made available for the [Stable Retro Contest](https://openai.com/blog/retro-contest/).

You can create and view replay files using the [The Integration UI](integration.md#integration-ui) (Game > Play Movie…).  If you want to use replay files from Python, see the following sections.

### Record

If you have an agent playing a game, you can record the gameplay to a `.bk2` file for later processing:

```python
import stable_retro

env = stable_retro.make(game='Airstriker-Genesis-v0', record='.')
env.reset()
while True:
    _, _, terminate, truncate, _ = env.step(env.action_space.sample())
    if terminate or truncate:
        break
env.stop_record()
env.close()
```

For a complete episode, enable automatic recording or call
`env.record_movie(path)` before `env.reset()`. The BK2 header contains
`StableRetroStart Reset` and the first input is the neutral reset frame.
The player evaluates this frame once to initialize the scenario.

To record part of an episode, call `env.record_movie(path)` after reset.
The header contains `StableRetroStart Snapshot`. Playback restores the
emulator state immediately before the first recorded input, then plays
every input, including a leading `advance_frames()`. A snapshot starts a
fresh scenario. Earlier reward totals and Lua history are outside the clip.

### Playback

For Python playback, `load_movie()` uses the game’s default scenario and
positions the reader at the first gameplay input. For older files without a
start mode it assumes the first input is the reset frame, unless marked as
advanced. Check `movie.is_frame_advance` after each successful `movie.step()`
to preserve the timing of rewards, termination checks and Lua callbacks.

```python
from stable_retro.scripts.playback_movie import load_movie

env, movie, duration = load_movie("Airstriker-Genesis-v0-Level1-000000.bk2")

while movie.step():
    keys = []
    for p in range(movie.players):
        for i in range(env.num_buttons):
            keys.append(movie.get_key(i, p))
    if movie.is_frame_advance:
        env.advance_frames(action=keys)
    else:
        env.step(keys)
movie.close()
env.close()
```

The `playback_movie` command keeps every frame in video and action exports.
With `--npy-actions`, the output archive includes a boolean `frame_advance`
array aligned with `actions`. In `--csv-out` reports, episode length counts
scenario steps and elapsed time includes the advanced frames.
Use `--ending 60` to append 60 neutral frames to the video or
`--ending -60` to render just the final 60 frames. Video padding skips
scenario evaluation and leaves action, info and CSV exports unchanged.

### Render to Video

This requires [ffmpeg](https://www.ffmpeg.org/) to be installed and writes the output to the directory that the input file is located in.

```shell
python3 -m stable_retro.scripts.playback_movie Airstriker-Genesis-v0-Level1-000000.bk2
```
