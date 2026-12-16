# Python API

## RetroEnv

The Python API consists primarily of [`stable_retro.make()`](#stable_retro.make), [`stable_retro.RetroEnv`](#stable_retro.RetroEnv), and a few enums.  The main function most users will want is [`stable_retro.make()`](#stable_retro.make).

### stable_retro.make(game, state=State.DEFAULT, inttype=stable_retro.data.Integrations.DEFAULT, \*\*kwargs)

Create and return a `RetroEnv` for the requested game and options.

### *class* stable_retro.RetroEnv(game, state=retro.State.DEFAULT, scenario=None, info=None, use_restricted_actions=retro.Actions.FILTERED, record=False, players=1, inttype=retro.data.Integrations.STABLE, obs_type=retro.Observations.IMAGE, render_mode='human', controller_devices=None)

Gym Retro environment class

Provides a Gym interface to classic video games

Initialize a Retro environment for a specific game/state configuration.

If you want to specify either the default state named in the game integration’s `metadata.json` or specify that you want to start from the initial power on state of the console, you can use the [`stable_retro.State`](#stable_retro.State) enum:

### *class* stable_retro.State(value, names=None, \*, module=None, qualname=None, type=None, start=1, boundary=None)

Special values for setting the restart state of the environment.  You can
also specify a string that is the name of the `.state` file

#### DEFAULT *= -1*

Start the game at the default savestate from `metadata.json`

#### NONE *= 0*

Start the game at the power on screen for the emulator

## Actions

There are a few possible action spaces included with [`stable_retro.RetroEnv`](#stable_retro.RetroEnv):

### *class* stable_retro.Actions(value, names=None, \*, module=None, qualname=None, type=None, start=1, boundary=None)

Different settings for the action space of the environment

#### ALL *= 0*

MultiBinary action space with no filtered actions

#### DISCRETE *= 2*

Discrete action space for filtered actions

#### MULTI_DISCRETE *= 3*

MultiDiscete action space for filtered actions

You can also create your own action spaces derived from these.  For an example, see [discretizer.py](https://github.com/farama-foundation/stable-retro/blob/main/stable_retro/examples/discretizer.py).  This file shows how to use `stable_retro.Actions.Discrete` as well as how to make a custom wrapper that reduces the action space from `126` actions to `7`

## Observations

The default observations are RGB images of the game, but you can view RAM values instead (often much smaller than the RGB images and also your agent can observe the game state more directly).  If you want variable values, any variables defined in `data.json` will appear in the `info` dict after each step.

### *class* stable_retro.Observations(value, names=None, \*, module=None, qualname=None, type=None, start=1, boundary=None)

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
register the environment:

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

Stable Retro can create  [.bk2](http://tasvideos.org/Bizhawk/BK2Format.html) files which are recordings of an initial game state and a series of button presses.  Because the emulators are deterministic, you will see the same output each time you play back this file.  Because it only stores button presses, the file can be about 1000 times smaller than storing the full video.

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
```

### Playback

Given a `.bk2` file you can load it in python and either play it back or use the actions for training.

```python
import stable_retro

movie = stable_retro.Movie('Airstriker-Genesis-Level1-000000.bk2')
movie.step()

env = stable_retro.make(
    game=movie.get_game(),
    state=None,
    # bk2s can contain any button presses, so allow everything
    use_restricted_actions=stable_retro.Actions.ALL,
    players=movie.players,
)
env.initial_state = movie.get_state()
env.reset()

while movie.step():
    keys = []
    for p in range(movie.players):
        for i in range(env.num_buttons):
            keys.append(movie.get_key(i, p))
    env.step(keys)
```

### Render to Video

This requires [ffmpeg](https://www.ffmpeg.org/) to be installed and writes the output to the directory that the input file is located in.

```shell
python3 -m stable_retro.scripts.playback_movie Airstriker-Genesis-Level1-000000.bk2
```
