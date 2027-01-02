# Changelog

## Unreleased

* fix importing interleaved Super Magic Drive (`.smd`) Genesis ROMs, which the importer never matched to their games
* fix `playback_movie` failing to find experimental and contrib games when its worker processes are spawned (the default on macOS and Windows)
* add experimental Game Boy integrations for Castlevania: The Adventure, Kirby's Dream Land and Pokemon Blue
* add an experimental FBNeo (Arcade) integration for The King of Fighters '94
* add NES integrations for Metroid, Batman: The Video Game and Super Mario Bros. 2 (USA)
* add experimental NES integrations for Contra, Mega Man 3 and Super Mario Bros. / Duck Hunt (USA)
* extend the Mega Man and Mega Man 2 NES integrations with more RAM variables and a start state for each Robot Master stage
* initialize unused save-state bytes for deterministic serialization and movie roundtrips

## 1.0.1

* move package metadata to `pyproject.toml` so published PyPI metadata exposes current project details correctly
* update published Python support metadata to match current support: drop Python 3.8 and 3.9, add Python 3.13 and 3.14

## 1.0.0

* add `EzPickle` support for `RetroEnv` to improve compatibility with multiprocessing/vectorized RL tooling
  * pickling recreates environments from constructor arguments
  * live emulator/viewer/movie runtime handles are not serialized

## 0.9.9

* fix human-mode rendering regression that could show a blank white window on some systems
* add four experimental RPG integrations
* clean up NHL94 environments
* documentation updates, including supported games table and Linux/macOS installation guides
* add paper/reference documentation

## 0.9.8

* fix packaging issue in `0.9.7` wheels where `data/stable` was empty

## 0.9.7

* add experimental Nintendo 64 core integration
* add experimental Nintendo DS core integration (MelonDS)
* add experimental Dreamcast core integration (Flycast)
* fix rendering/observations for vertical-screen games
* fix crash when integrating arcade games

### Breaking Changes (with backward compatibility)

**Package import name changed from `retro` to `stable_retro`**

- Users should now use `import stable_retro` instead of `import retro`
- The old `import retro` will continue to work with a deprecation warning for backward compatibility
- This change aligns the Python import name with the PyPI package name `stable-retro`
- All internal code has been updated to use `stable_retro`
- Documentation updated to reflect the new import name
- Backward compatibility will be maintained for multiple versions to allow gradual migration

## 0.9.6

* add FBNeo core support (arcade ROMs)
* fix retro/examples scripts for modern Gymnasium

## 0.9.5

* packaging/CI fixes for source distribution and build artifacts

## 0.9.4

* macOS build/CI support updates (including macos-14)
* build system dependency/version bumps for improved compatibility

## 0.9.3

* add Python 3.11 and 3.12 support (including manylinux wheels)
* fix build issues on Apple Silicon (M-series)

## 0.9.2

* build and publish manylinux wheels via cibuildwheel
* integration tool build fixes/workarounds

## 0.9.1

* add Apple Silicon (arm64) support
* add Windows build support for Python 3.10
* upgrade from Gym to Gymnasium
* add Sega 32X core support
* add Sega Saturn core support
* add Sega CD core support

## 0.9.0

* fix cores build on GCC 10
* add option to record interactive gameplay

## 0.8.0

* add python 3.8 support
* drop python 3.5 due to build issues on windows

## 0.7.1

* fix discrete and multi-discrete action space filtering
* fix random printfs when making environments
* data fixes for AeroStar-GameBoy, ChaseHQII-Genesis, Geimos-Nes, MagicalTaruruutoKun-Genesis,  KanshakudamaNageKantarouNoToukaidouGojuusanTsugi-Nes, TigerHeli-Nes (may change reward for these games, mostly these are bug fixes)
# python 3.5 compatibility fix (thanks @kieran-lemayai!)
* fix for new pyglet minor version that breaks backward compatibility (thanks @fsimond!)
* json parsing fix (thanks @eaplatanios!)
* minor memory leak fix (thanks @eaplatanios!)

## 0.7.0

* move some buggy games from the `stable` integrations folder to `experimental`
* minor bug fixes including fixes to a few game scenarios
* more docs
* add ability to use arbitrary additional integration directories
* integration UI searches for current Python's Gym Retro data directory
* import script can now accept files in addition to directories
* you can now use RAM observations by sending `obs_type=stable_retro.Observations.RAM` to `stable_retro.make`
* update Atari 2600 emulator

## 0.6.0

* add cores for GB/C, GBA, GG, NES, SMS, SNES, TurboGrafx
* add integration UI and searching
* add basic scenario access to Lua
* improve testing tooling
* multi-agent support
* cleaned up API:
  * everything involving data, e.g. game and state listing, file lookup and data path handling, has been moved into retro.data
  * importing retro.data.experiment or retro.data.contrib includes additional games and data that may not be as well-tested
  * retro.ACTIONS_* and retro.STATE_* have been replaced with retro.Actions.* and retro.State.* enums
  * retro.data.GameData objects no longer need an associated RetroEmulator object, though some functionality will not work
* add screen cropping
* added RetroEnv.get_action_meaning to describe the correlation between actions and buttons
* fixed d-pad action filtering so e.g. UP+DOWN+LEFT reduces to LEFT instead of NOOP
* add parallelism, lossless videos, info dict, disabling audio and numpy action dumping to playback_movies
* update LuaJIT to 2.1.0-beta3

## 0.5.6

* fix generating corrupted bk2s
* reliabilty fixes and minor enhancements to playback_movies

## 0.5.5

* allow Atari height to be different per game
* update pybind11 dependency
* add parallelism, lossless videos, info dict and numpy action dumping to playback_movies
* fix crashes with TensorFlow

## 0.5.4

* improved Windows support
* refreshed Python memory access
* build manylinux1-compatible wheels
* minor documentation fixes
* minor fixes to playback_movie script
* update Atari 2600 emulator

## 0.5.3

* fix Lua on Windows
* add Windows support to import.sega_classics
* only use system libzip if compatible

## 0.5.2

* initial public release
