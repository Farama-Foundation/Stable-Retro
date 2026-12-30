# Getting Started

Install Python for your operating system before installing Stable Retro. Some cores are incompatible with 32-bit operating systems, so Stable Retro requires a 64-bit OS.

```shell
pip3 install stable-retro
```

See the section {ref}`development` if you want to build Stable Retro yourself (this is only useful if you want to change the C++ code, not required to integrate new games).

## Create a Retro Environment

After installing you can now create a [Gymnasium](https://gymnasium.farama.org/) environment in Python:

```python
import stable_retro
env = stable_retro.make(game='Airstriker-Genesis-v0')
```

### Migration from gym-retro or older stable-retro

If you're migrating from gym-retro or an older version of stable-retro, note that the package import name has changed:

**Old way (deprecated but still works):**
```python
import retro  # Shows deprecation warning
env = retro.make(game='Airstriker-Genesis-v0')
```

**New way (recommended):**
```python
import stable_retro  # Use the full new name
env = stable_retro.make(game='Airstriker-Genesis-v0')

# Or use an alias for easier migration:
import stable_retro as retro  # Keeps your code working with minimal changes
env = retro.make(game='Airstriker-Genesis-v0')
```

The old `import retro` syntax will continue to work with a deprecation warning to ease migration.

`Airstriker-Genesis` has a non-commercial ROM that is included by default.

Please note that other ROMs are not included and you must obtain them yourself.  Most ROM hashes are sourced from their respective No-Intro SHA-1 sums.  See {ref}`importing-roms` for information about importing ROMs into Stable Retro.

## Example Usage

Stable Retro is useful primarily as a means to train RL on classic video games, though it can also be used to control those video games from Python.

Here are some example ways to use Stable Retro:

### Interactive Script

There is a Python script that lets you interact with the game using the Gymnasium interface.  Run it like this:

```shell
python3 -m stable_retro.examples.interactive --game Airstriker-Genesis-v0
```

You can use the arrow keys and the `X` key to control your ship and fire.  This Python script lets you try out an environment using only the Stable Retro Python API and is quite basic.  For a more advanced tool, check out the {ref}`integration-ui`.

### Random Agent

A random agent that chooses a random action on each timestep looks much like the example random agent for [Gymnasium](https://gymnasium.farama.org/):

```{literalinclude} ../stable_retro/examples/trivial_random_agent.py
```

A more full-featured random agent script is available in the examples dir:

```shell
python3 -m stable_retro.examples.random_agent --game Airstriker-Genesis-v0
```

It will print the current reward and will exit when the scenario is done. Note that it will throw an exception if no reward or scenario data is defined for that game. This script is useful to see if a scenario is properly set up and that the reward function isn't too generous.

### Brute

There is a simple but effective reinforcement learning algorithm called "the Brute" from ["Revisiting the Arcade Learning Environment"](https://arxiv.org/abs/1709.06009)  by Machado et al. which works on deterministic environments like Stable Retro games and is easy to implement.  To run the example:

```shell
python3 -m stable_retro.examples.brute --game Airstriker-Genesis-v0
```

This algorithm works by building up a sequence of button presses that do well in the game, it doesn't look at the screen at all.  It will print out the best reward seen so far while training.

### PPO

Train a convolutional policy on the bundled Airstriker ROM with [Proximal Policy Optimization](https://arxiv.org/abs/1707.06347) (PPO) and [Stable-Baselines3](https://github.com/DLR-RM/stable-baselines3).

```shell
python3 -m pip install "stable-baselines3[extra]"
python3 -m stable_retro.examples.ppo --game Airstriker-Genesis-v0 --num-envs 16 --timesteps 1000000
```

Each environment runs in its own process without opening a game window. Use `--num-envs` to set the number of processes (default 8) and `--timesteps` to set the total training target across all environments (default 100 million).

PPO collects 128 steps per environment before each update. With 16 environments, each rollout contains 2,048 steps. The example above finishes the last rollout at 1,001,472 steps.

### Save, evaluate and watch the trained agent

The example saves the model in the current directory as `ppo-<game>-<timestamp>.zip` and prints its path. It then evaluates the trained policy in a fresh environment for five episodes. The reported mean and standard deviation use the original scenario rewards, before the reward clipping used in training.

This command saves the model as `airstriker.zip`, evaluates it over ten episodes and opens a window to show one more episode.

```shell
python3 -m stable_retro.examples.ppo --game Airstriker-Genesis-v0 --num-envs 16 --timesteps 1000000 --save-path airstriker.zip --eval-episodes 10 --play
```

Only `--play` requires a display. Close the game window to end playback early. The saved model and evaluation results are already available at that point.

## Integrations

What games have already been integrated?  Note that this will display all defined environments, even ones for which ROMs are missing.

```python
import stable_retro
stable_retro.data.list_games()
```

The actual integration data can be seen in the [Stable Retro GitHub repository](https://github.com/farama-foundation/stable-retro/tree/main/stable_retro/data/stable).

(importing-roms)=

## Importing ROMs

If you have the correct ROMs on your computer (identified by the `rom.sha` file for each game integration), you can import them using the import script:

```shell
python3 -m stable_retro.import /path/to/your/ROMs/directory/
```

This will copy all matching ROMs to their corresponding Stable Retro game integration directories.

### Quake shareware

The experimental `Quake-Quake-v0` integration uses the freely distributable Quake v1.06 shareware data. Download the [pre-extracted shareware archive from Internet Archive](https://archive.org/download/msdos_Quake106_shareware/msdos_Quake106_shareware.zip). It contains `ID1/PAK0.PAK` directly, so DOSBox is not required. The archive SHA-1 is `58cd0c811ab428ebe916ee9fb61d91d867be92c9`.

Download and extract the PAK:

```shell
mkdir quake-shareware
wget -O quake-shareware.zip https://archive.org/download/msdos_Quake106_shareware/msdos_Quake106_shareware.zip
unzip quake-shareware.zip ID1/PAK0.PAK -d quake-shareware
```

The resulting `quake-shareware/ID1/PAK0.PAK` is 18,689,235 bytes and has SHA-1 `36b42dc7b6313fd9cabc0be8b9e9864840929735`. Import it into the experimental integration:

```shell
python3 -m stable_retro.import quake-shareware
```

Your ROMs must be in the {ref}`supported-roms` list and must already have an integration.  To add a ROM yourself, check out {ref}`game-integration`.

Many ROMs should be available from the [No-Intro Collection on Archive.org](https://archive.org/details/No-Intro-Collection_2016-01-03_Fixed) and the import script will search inside of zip files.
