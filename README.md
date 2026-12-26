[![Python](https://img.shields.io/pypi/pyversions/stable-retro.svg)](https://pypi.org/project/stable-retro/)
[![PyPI version](https://img.shields.io/pypi/v/stable-retro.svg)](https://pypi.org/project/stable-retro/)
[![Tests](https://img.shields.io/github/actions/workflow/status/Farama-Foundation/Stable-Retro/test-python.yml?branch=main&label=tests)](https://github.com/Farama-Foundation/Stable-Retro/actions/workflows/test-python.yml)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit&logoColor=white)](https://pre-commit.com/)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

<p align="center">
  <a href="https://stable-retro.farama.org/">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/_static/img/stable-retro-text-transparent-white.png">
      <source media="(prefers-color-scheme: light)" srcset="docs/_static/img/stable-retro-text-transparent.png">
      <img alt="Stable-Retro" src="https://raw.githubusercontent.com/Farama-Foundation/Stable-Retro/main/docs/_static/img/stable-retro-text-transparent.png" width="500px">
    </picture>
  </a>
</p>

Turn classic video games into Gymnasium environments for reinforcement learning.

[Documentation](https://stable-retro.farama.org/) · [PyPI](https://pypi.org/project/stable-retro/) · [Contributing](CONTRIBUTING.md) · [Issues](https://github.com/Farama-Foundation/Stable-Retro/issues) · [Farama Discord](https://discord.gg/PfR7a79FpQ)

We welcome pull requests for new games and features.

- [Supported emulators](docs/supported_emulators.md)
- [Supported games/envs](docs/supported_games.md)

## Emulated Systems

| System| Linux | Windows | Apple |
| --- | --- | --- | --- |
| Atari 2600 | ✓ | ✓ | ✓ |
| NES | ✓ | ✓ | ✓ |
| SNES| ✓ | ✓ | ✓ |
| Nintendo 64 | ✓† | ✓† | — |
| Nintendo DS | ✓ | ✓ | ✓ |
| Gameboy/Color | ✓ | ✓ | ✓ |
| Gameboy Advance| ✓ | ✓ | ✓ |
| Sega Genesis | ✓ | ✓ | ✓ |
| Sega Master System | ✓ | ✓ | ✓ |
| Sega CD | ✓ | ✓ | ✓ |
| Sega 32X | ✓ | ✓ | ✓ |
| Sega Saturn | ✓ | ✓ | ✓ |
| Sega Dreamcast | ✓‡ | — | — |
| PC Engine | ✓ | ✓ | ✓ |
| Arcade Machines | ✓ | ✓ | — |

† Built by default when BUILD_N64=ON and OpenGL headers are available. If headers are missing, the build skips the N64 core.

‡ Only available when hardware rendering is enabled (ENABLE_HW_RENDER=ON). Hardware rendering support is currently Linux-only in this project.

**Experimental** [analog stick input for N64 and Dreamcast](docs/controllers.md#experimental-analog-sticks) is opt-in. Verify the controls in your game before training. BK2 recording is unavailable in this mode.

## Supported Games

Currently over 1000 games are integrated including:

| Category | Games |
| --- | --- |
| Platformers | Super Mario World, Sonic The Hedgehog 2, Mega Man 2, Castlevania IV |
| Fighters | Mortal Kombat Trilogy, Street Fighter II, Fatal Fury, King of Fighters '98 |
| Sports | NHL94, NBA Jam, Baseball Stars |
| Puzzle | Tetris, Columns |
| Shmups | 1943, Thunder Force IV, Gradius III, R-Type |
| BeatEmUps | Streets Of Rage, Double Dragon, TMNT 2: The Arcade Game, Golden Axe, Final Fight |
| Racing | Super Hang On, F-Zero, OutRun |
| RPGs (experimental) | Pokemon Red, Legend Of Zelda, Final Fantasy, Dragon Warrior |

> **Note:** If the game you want is not included but is supported by one of the systems in the list above, an integration tool is provided to help add new games.

## Installation

```
pip3 install stable-retro
```
or if the above doesn't work for your platform:
```
pip3 install git+https://github.com/Farama-Foundation/stable-retro.git
```

If you plan to integrate new ROMs, states or emulator cores or plan to edit an existing env:
```
git clone https://github.com/Farama-Foundation/stable-retro.git
cd stable-retro
pip3 install -e .
```

For platform-specific instructions including building from source, optional core dependencies, and the Integration UI:
- [Linux Installation](docs/linux_installation.md) - Ubuntu/Debian dependencies, N64 and Dreamcast core setup, WSL2 guide
- [macOS Installation](docs/macos_installation.md) - Apple Silicon build instructions, Homebrew dependencies

## Train a PPO agent on Airstriker

Stable Retro includes the Airstriker ROM. After installing Stable Retro, install Stable-Baselines3 and run the built-in PPO example with 16 parallel environments.

```bash
python3 -m pip install "stable-baselines3[extra]"
python3 -m stable_retro.examples.ppo --game Airstriker-Genesis-v0 --num-envs 16 --timesteps 1000000
```

`--timesteps` sets the total training target across all environments. PPO finishes the last rollout, so the final count may be slightly higher. The example defaults to 8 environments and 100 million timesteps.

After training, the example saves the model as a timestamped ZIP file in the current directory. It then runs five evaluation episodes and prints the mean and standard deviation of the returns. Use `--save-path airstriker.zip` to choose the filename and `--eval-episodes` to change the episode count.

**To watch the trained agent play**, add `--play` to the command. Training and evaluation run headlessly. Playback opens a window for one additional episode.

## Documentation & Tutorials

See the [getting started guide](https://stable-retro.farama.org/getting_started/) for installation, game imports, and your first environment.

See [LICENSES.md](https://github.com/Farama-Foundation/stable-retro/blob/main/LICENSES.md) for information on the licenses of the individual cores.

| Topic | Description |
| --- | --- |
| [Windows WSL2 Setup](https://www.youtube.com/watch?v=vPnJiUR21Og) | Step-by-step guide for setting up stable-retro on Windows 11 with WSL2 and Ubuntu 22.04 |
| [Game Integration Tool](https://www.youtube.com/playlist?list=PLmwlWbdWpZVvWqzOxu0jVBy-CaRpYha0t) | Playlist covering how to use the integration tool to add new games |
| [RetroArch + ML Models](https://www.youtube.com/watch?v=hkOcxJvJVjk) | Running a custom RetroArch build that supports overriding player input with trained models |

## ROMs and BIOS files

Each game integration has files listing memory locations for in-game variables, reward functions based on those variables, episode end conditions, savestates at the beginning of levels and a file containing hashes of ROMs that work with these files.

Stable Retro includes some non-commercial ROMs for testing, including Airstriker. You must supply other ROMs yourself.  Most ROM hashes are sourced from their respective No-Intro SHA-1 sums.

Run this command in the folder containing your ROMs. The importer matches each ROM’s checksum to a game integration and copies matching ROMs into the corresponding game folders.
```bash
python3 -m stable_retro.import .
```

Some platforms like Sega Saturn and Dreamcast also need to be provided a BIOS.
 [List of BIOS names and checksums](docs/core_bios.md).

The following non-commercial Sega Genesis ROM is included with Stable Retro for testing purposes:
- [Airstriker](https://pdroms.de/genesis/airstriker-v1-50-genesis-game) by Electrokinesis

 [List of other included ROMs](docs/included_roms.md).

## Contributing & Support

[See CONTRIBUTING.md](https://github.com/Farama-Foundation/stable-retro/blob/main/CONTRIBUTING.md)

For any issues, suggestions, or discussions related to Stable-Retro, please use [GitHub Issues](https://github.com/Farama-Foundation/stable-retro/issues) or the Farama Foundation's [Discord](https://discord.gg/PfR7a79FpQ).

## Supported specs:

Platforms:
- Windows 10, 11 (via WSL2)
- macOS 10.13 (High Sierra), 10.14 (Mojave)
- Linux (manylinux1). Ubuntu 24.04 is recommended

CPU with `SSE3` or better

## Citation

```
@misc{stable-retro,
  author = {Poliquin, Mathieu},
  title = {Stable Retro, a maintained fork of OpenAI's gym-retro},
  year = {2026},
  publisher = {GitHub},
  journal = {GitHub repository},
  howpublished = {\url{https://github.com/Farama-Foundation/stable-retro}},
}
```

## Papers

See [Research Mentions](docs/mentions.md) for the full list of papers and theses mentioning Stable Retro.

*	[Exploration-Driven Generative Interactive Environments](https://arxiv.org/pdf/2504.02515)
*	[Gymnasium: A Standardized Interface for Reinforcement Learning Environments](https://openreview.net/pdf?id=qPMLvJxtPK)
*	[IPR-1: Interactive Physical Reasoner](https://arxiv.org/html/2511.15407v1)
*	[SAFE-SMART: Safety Analysis and Formal Evaluation using STL Metrics for Autonomous RoboTs](https://arxiv.org/html/2511.17781v1)
*	[General Modular Harness for LLM Agents in Multi-Turn Gaming Environments](https://arxiv.org/abs/2507.11633v1)
*	[ReactiveGWM: Steering NPC in Reactive Game World Models](https://arxiv.org/pdf/2605.15256)
*	[Dissecting Discrete Soft Actor-Critic: Limitations and Principled Alternatives](https://arxiv.org/pdf/2509.09838)
*	[StatePlay: State-Aware Game World Models for Mechanics-Consistent Generation](https://arxiv.org/html/2607.26754v1)
*	[FootsiesGym: A Fighting Game Benchmark for TwoPlayer Zero-Sum Imperfect-Information Games](https://arxiv.org/pdf/2607.06514)
*	[LiveAct: Towards Real-Time Multi-Agent World Models with Heterogeneous Action Interfaces](https://arxiv.org/abs/2610.29408)
