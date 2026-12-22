---
hide-toc: true
firstpage:
lastpage:
---

```{project-logo} _static/img/stable-retro-text-transparent.png
:alt: Stable-Retro Logo
:class: farama-black-logo-invert
```

```{project-heading}
Retro games for Reinforcement Learning
```

```{figure} _static/img/retro_games.png
   :alt: Stable-retro gif
   :width: 500
```

**Stable-Retro is a maintained fork of OpenAI’s Retro library.**

stable-retro lets you turn classic video games into Gymnasium environments for reinforcement learning. Supported plateforms includes Sega Master System/Genesis/CD/32X/Saturn/Dreamcast, NES, SNES, Nintendo 64/DS, Atari 2600, Arcade Machines and more

- {doc}`Supported emulators <supported_emulators>`
- {doc}`Supported games <supported_games>`

See {doc}`getting_started` for instructions on running this PPO example with the bundled Airstriker ROM.

```{literalinclude} ../stable_retro/examples/ppo.py
:language: python
```

```{toctree}
:hidden:
:caption: Introduction

getting_started.md
linux_installation.md
macos_installation.md
included_roms.md
core_bios.md
supported_emulators.md
gpu_emulation.md
supported_games.md
developing.md
integration.md
controllers.md
python.md
mentions.md
```

[//]: # (```{toctree})
[//]: # (:hidden:)
[//]: # (:caption: Environments)
[//]: # ()
[//]: # (```)

```{toctree}
:hidden:
:caption: Development

release_notes.md
Github <https://github.com/Farama-Foundation/stable-retro>
Contribute to the Docs <https://github.com/Farama-Foundation/stable-retro/blob/main/docs/README.md>
```
[//]: # (release_notes/index)
