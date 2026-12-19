# Release Notes

## stable-retro v1.0.2

*Released on 2026-11-29 - [GitHub](https://github.com/Farama-Foundation/Stable-Retro/releases/tag/v1.0.2)*

### What’s Changed

* Drop Python 3.10 support
* Support four-player controllers and explicit core devices
* Fix Apple Silicon emulator compatibility and Python 3.14 rendering tests
* Re-enable Linux ARM binary wheel builds
* Add NES integrations: Metroid, Batman, Super Mario Bros. 2
* Add experimental NHL94 SNES integration
* Add NHL94 Genesis training savestates
* Fix macOS integration file dialogs
* Fix legacy zlib headers breaking macOS builds
* Replace retired macOS 14 CI runner with macOS 15
* Further migration to Ubuntu latest
* Improve Copilot repository onboarding

**Full Changelog**: [https://github.com/Farama-Foundation/Stable-Retro/compare/v1.0.1…v1.0.2](https://github.com/Farama-Foundation/Stable-Retro/compare/v1.0.1...v1.0.2)

## stable-retro v1.0.1

*Released on 2026-06-25 - [GitHub](https://github.com/Farama-Foundation/Stable-Retro/releases/tag/v1.0.1)*

### What’s Changed

* drop Python 3.8/3.9 and add Python 3.13/3.14
* doc: add new papers reference to README
* nhl94 state update

**Full Changelog**: [https://github.com/Farama-Foundation/Stable-Retro/compare/v1.0.0…v1.0.1](https://github.com/Farama-Foundation/Stable-Retro/compare/v1.0.0...v1.0.1)

## stable-retro v1.0.0

*Released on 2026-04-07 - [GitHub](https://github.com/Farama-Foundation/Stable-Retro/releases/tag/v1.0.0)*

### What’s Changed

* feat: add EzPickle support for RetroEnv
* fix: avoid eager retro.rendering import in headless compat shim
* fix: exclude roms from pre-commit check
* docs: add basic docstrings for key stable_retro Python APIs

## stable-retro v0.9.9

*Released on 2026-02-15 - [GitHub](https://github.com/Farama-Foundation/Stable-Retro/releases/tag/v0.9.9)*

- add experimental RPG integrations (4)
- fix: nhl94 (all envs) clean-up
- fix(rendering): restore human-mode blit path to prevent blank white window bug
- docs: update readme with table of supported games + add Linux/MacOS pages for installation instructions

## stable-retro v0.9.8

*Released on 2025-12-28 - [GitHub](https://github.com/Farama-Foundation/Stable-Retro/releases/tag/v0.9.8)*

### What’s Changed

* Fix: empty data/stable folder in 0.9.7 wheels

## stable-retro v0.9.7

*Released on 2025-12-27 - [GitHub](https://github.com/Farama-Foundation/Stable-Retro/releases/tag/v0.9.7)*

### What’s Changed

* N64 core integration
* Dreamcast core integration
* Nintendo DS core integration
* Fix crash when integrating Arcade games (FBNeo core)
* Fix render and obs when game is meant for vertical screens
* Fix Sega Saturn screen dimensions
* Fix update install instructions and CMakeLists.txt to fix build issue with GL dependencies
* Support explicit versioning
* Refactor: rename package from retro to stable_retro with compat shim
* Add benchmark script for retro cores
* docs: add supported emulators and games pages

**Full Changelog**: [https://github.com/Farama-Foundation/stable-retro/compare/v0.9.6…v0.9.7](https://github.com/Farama-Foundation/stable-retro/compare/v0.9.6...v0.9.7)

## stable-retro 0.9.6

*Released on 2025-12-03 - [GitHub](https://github.com/Farama-Foundation/Stable-Retro/releases/tag/v0.9.6)*

### What’s Changed

* Add Support for FBNeo core (arcade roms) by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/175](https://github.com/Farama-Foundation/stable-retro/pull/175)
* NHL94-Genesis: Add the ram addresses for all players by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/155](https://github.com/Farama-Foundation/stable-retro/pull/155)
* NHL94 (1on1): Add goalie orientation and velocities ram addresses by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/157](https://github.com/Farama-Foundation/stable-retro/pull/157)
* Bug fixes for scripts in ./retro/examples for modern Gymnasium by @tylerwight in [https://github.com/Farama-Foundation/stable-retro/pull/163](https://github.com/Farama-Foundation/stable-retro/pull/163)
* Add papers section to README by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/170](https://github.com/Farama-Foundation/stable-retro/pull/170)

### New Contributors

* @tylerwight made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/163](https://github.com/Farama-Foundation/stable-retro/pull/163)

**Full Changelog**: [https://github.com/Farama-Foundation/stable-retro/compare/v0.9.5…v0.9.6](https://github.com/Farama-Foundation/stable-retro/compare/v0.9.5...v0.9.6)

## stable-retro 0.9.5

*Released on 2025-05-22 - [GitHub](https://github.com/Farama-Foundation/Stable-Retro/releases/tag/v0.9.5)*

### What’s Changed

* Fix duplicate name error with upload artifact in build-publish.yml by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/151](https://github.com/Farama-Foundation/stable-retro/pull/151)

## stable-retro v0.9.4

*Released on 2025-04-06 - [GitHub](https://github.com/Farama-Foundation/Stable-Retro/releases/tag/v0.9.4)*

### What’s Changed

* Added X and Y positions for player and enemy in Mortal Kombat 2 - Genesis by @Ibrahim-Benkhedda in [https://github.com/Farama-Foundation/stable-retro/pull/132](https://github.com/Farama-Foundation/stable-retro/pull/132)
* Update build-publish.yml to include macos-14 by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/147](https://github.com/Farama-Foundation/stable-retro/pull/147)

### New Contributors

* @Ibrahim-Benkhedda made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/132](https://github.com/Farama-Foundation/stable-retro/pull/132)

**Full Changelog**: [https://github.com/Farama-Foundation/stable-retro/compare/v0.9.3…v0.9.4](https://github.com/Farama-Foundation/stable-retro/compare/v0.9.3...v0.9.4)

## stable-retro 0.9.3

*Released on 2025-01-17 - [GitHub](https://github.com/Farama-Foundation/Stable-Retro/releases/tag/v0.9.3)*

### What’s Changed

* Updated installation instruction in README.md by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/74](https://github.com/Farama-Foundation/stable-retro/pull/74)
* Update GitHub link to correct repo by @seanpai96 in [https://github.com/Farama-Foundation/stable-retro/pull/75](https://github.com/Farama-Foundation/stable-retro/pull/75)
* Added player 2 fullstar variable to NHL941on1 data.json by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/76](https://github.com/Farama-Foundation/stable-retro/pull/76)
* Disable capnproto in UI CMakeLists.txt to fix link error when building integration tool by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/78](https://github.com/Farama-Foundation/stable-retro/pull/78)
* Add new state to NHL941on1 env by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/80](https://github.com/Farama-Foundation/stable-retro/pull/80)
* Py311 + Py312 support by @thatguy11325 in [https://github.com/Farama-Foundation/stable-retro/pull/79](https://github.com/Farama-Foundation/stable-retro/pull/79)
* Add new states to NHL941on1-Genesis env by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/81](https://github.com/Farama-Foundation/stable-retro/pull/81)
* Enable building Python 3.12 manylinux wheels  by @mwydmuch in [https://github.com/Farama-Foundation/stable-retro/pull/82](https://github.com/Farama-Foundation/stable-retro/pull/82)
* Updated supported pythons in README.md by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/83](https://github.com/Farama-Foundation/stable-retro/pull/83)
* Update getting_started.md by @badfilms in [https://github.com/Farama-Foundation/stable-retro/pull/84](https://github.com/Farama-Foundation/stable-retro/pull/84)
* Added extra vars to NHL941on1 env data.json by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/85](https://github.com/Farama-Foundation/stable-retro/pull/85)
* Add set_value function to retro_env.py by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/86](https://github.com/Farama-Foundation/stable-retro/pull/86)
* NHL94 env data.json: fix p1_x variable addr and type by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/87](https://github.com/Farama-Foundation/stable-retro/pull/87)
* Added link to extra examples in README.md by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/88](https://github.com/Farama-Foundation/stable-retro/pull/88)
* Add Code of conduct file by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/89](https://github.com/Farama-Foundation/stable-retro/pull/89)
* Add funding yml by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/90](https://github.com/Farama-Foundation/stable-retro/pull/90)
* NHL941on1 env: Fix fullstar var ram address in data.json by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/92](https://github.com/Farama-Foundation/stable-retro/pull/92)
* Added stable-retro black and white logos by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/93](https://github.com/Farama-Foundation/stable-retro/pull/93)
* NHL94 env: fix bogus some bogus ram addresses in data.json by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/94](https://github.com/Farama-Foundation/stable-retro/pull/94)
* Added NHL942on2 env by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/95](https://github.com/Farama-Foundation/stable-retro/pull/95)
* NHL941on1 env:  Added player velocities in data.json by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/96](https://github.com/Farama-Foundation/stable-retro/pull/96)
* Update logo by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/98](https://github.com/Farama-Foundation/stable-retro/pull/98)
* Integrate Farama Notifications by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/99](https://github.com/Farama-Foundation/stable-retro/pull/99)
* NHL942on2 env: Update data.json by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/102](https://github.com/Farama-Foundation/stable-retro/pull/102)
* Update **init**.py by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/103](https://github.com/Farama-Foundation/stable-retro/pull/103)
* NHL942on2 env: Update data.json by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/104](https://github.com/Farama-Foundation/stable-retro/pull/104)
* NHL942on2 env: Update data.json by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/105](https://github.com/Farama-Foundation/stable-retro/pull/105)
* Updated README.md,: added tutorial, fixed typos by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/106](https://github.com/Farama-Foundation/stable-retro/pull/106)
* Add gtag by @mgoulao in [https://github.com/Farama-Foundation/stable-retro/pull/109](https://github.com/Farama-Foundation/stable-retro/pull/109)
* Add dependabot.yml by @pseudo-rnd-thoughts in [https://github.com/Farama-Foundation/stable-retro/pull/114](https://github.com/Farama-Foundation/stable-retro/pull/114)
* Bump pypa/cibuildwheel from 2.15.0 to 2.20.0 by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/119](https://github.com/Farama-Foundation/stable-retro/pull/119)
* Bump docker/setup-qemu-action from 2 to 3 by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/116](https://github.com/Farama-Foundation/stable-retro/pull/116)
* Bump actions/setup-python from 4 to 5 by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/118](https://github.com/Farama-Foundation/stable-retro/pull/118)
* Bump setuptools from 65.5.1 to 70.0.0 in /docker/linux/build_scripts by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/110](https://github.com/Farama-Foundation/stable-retro/pull/110)
* Bump actions/download-artifact from 3 to 4 by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/120](https://github.com/Farama-Foundation/stable-retro/pull/120)
* Bump pypa/cibuildwheel from 2.20.0 to 2.21.0 by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/122](https://github.com/Farama-Foundation/stable-retro/pull/122)
* Bump pypa/cibuildwheel from 2.21.0 to 2.21.1 by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/123](https://github.com/Farama-Foundation/stable-retro/pull/123)
* Fix build issues on Apple silicon M-series macs by @mode80 in [https://github.com/Farama-Foundation/stable-retro/pull/124](https://github.com/Farama-Foundation/stable-retro/pull/124)
* Bump pypa/cibuildwheel from 2.21.1 to 2.21.2 by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/125](https://github.com/Farama-Foundation/stable-retro/pull/125)
* Update README.md by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/129](https://github.com/Farama-Foundation/stable-retro/pull/129)
* Fix pre-commit check errors by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/130](https://github.com/Farama-Foundation/stable-retro/pull/130)

### New Contributors

* @seanpai96 made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/75](https://github.com/Farama-Foundation/stable-retro/pull/75)
* @thatguy11325 made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/79](https://github.com/Farama-Foundation/stable-retro/pull/79)
* @badfilms made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/84](https://github.com/Farama-Foundation/stable-retro/pull/84)
* @mode80 made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/124](https://github.com/Farama-Foundation/stable-retro/pull/124)

**Full Changelog**: [https://github.com/Farama-Foundation/stable-retro/compare/v0.9.2…v0.9.3](https://github.com/Farama-Foundation/stable-retro/compare/v0.9.2...v0.9.3)

## stable-retro v0.9.2

*Released on 2023-10-16 - [GitHub](https://github.com/Farama-Foundation/Stable-Retro/releases/tag/v0.9.2)*

### What’s Changed

* Add ci testing by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/6](https://github.com/Farama-Foundation/stable-retro/pull/6)
* Update testing CI by @pseudo-rnd-thoughts in [https://github.com/Farama-Foundation/stable-retro/pull/9](https://github.com/Farama-Foundation/stable-retro/pull/9)
* Ci fixes by @onaclov2000 in [https://github.com/Farama-Foundation/stable-retro/pull/12](https://github.com/Farama-Foundation/stable-retro/pull/12)
* Remove travis by @pseudo-rnd-thoughts in [https://github.com/Farama-Foundation/stable-retro/pull/10](https://github.com/Farama-Foundation/stable-retro/pull/10)
* Update setup.py by @pseudo-rnd-thoughts in [https://github.com/Farama-Foundation/stable-retro/pull/11](https://github.com/Farama-Foundation/stable-retro/pull/11)
* Add c++ ci testing by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/16](https://github.com/Farama-Foundation/stable-retro/pull/16)
* windows 3.10 build capability by @onaclov2000 in [https://github.com/Farama-Foundation/stable-retro/pull/15](https://github.com/Farama-Foundation/stable-retro/pull/15)
* Added example in README.md by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/17](https://github.com/Farama-Foundation/stable-retro/pull/17)
* Remove Docker Gcp code. by @onaclov2000 in [https://github.com/Farama-Foundation/stable-retro/pull/20](https://github.com/Farama-Foundation/stable-retro/pull/20)
* Broken link checking by @onaclov2000 in [https://github.com/Farama-Foundation/stable-retro/pull/25](https://github.com/Farama-Foundation/stable-retro/pull/25)
* Update testing by @pseudo-rnd-thoughts in [https://github.com/Farama-Foundation/stable-retro/pull/14](https://github.com/Farama-Foundation/stable-retro/pull/14)
* Add farama style website by @pseudo-rnd-thoughts in [https://github.com/Farama-Foundation/stable-retro/pull/23](https://github.com/Farama-Foundation/stable-retro/pull/23)
* Updates to docs by @mgoulao in [https://github.com/Farama-Foundation/stable-retro/pull/27](https://github.com/Farama-Foundation/stable-retro/pull/27)
* Fix website build by @pseudo-rnd-thoughts in [https://github.com/Farama-Foundation/stable-retro/pull/28](https://github.com/Farama-Foundation/stable-retro/pull/28)
* Add extra data to Pong-Atari2600 by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/18](https://github.com/Farama-Foundation/stable-retro/pull/18)
* Remove /retro/cores as it’s a duplicate of /cores by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/30](https://github.com/Farama-Foundation/stable-retro/pull/30)
* Publish linux by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/31](https://github.com/Farama-Foundation/stable-retro/pull/31)
* Sega 32x emulator integration by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/32](https://github.com/Farama-Foundation/stable-retro/pull/32)
* Apple silicon support by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/34](https://github.com/Farama-Foundation/stable-retro/pull/34)
* Fixed CmakeLists.txt to build libzip again by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/35](https://github.com/Farama-Foundation/stable-retro/pull/35)
* Integrate MoonPatrol-Atari2600 by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/36](https://github.com/Farama-Foundation/stable-retro/pull/36)
* New pre-commit hooks by @victorsevero in [https://github.com/Farama-Foundation/stable-retro/pull/38](https://github.com/Farama-Foundation/stable-retro/pull/38)
* Fix installation with git via pip by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/37](https://github.com/Farama-Foundation/stable-retro/pull/37)
* Add badges to match Gymnasium by @elliottower in [https://github.com/Farama-Foundation/stable-retro/pull/43](https://github.com/Farama-Foundation/stable-retro/pull/43)
* Fix docs version bug by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/45](https://github.com/Farama-Foundation/stable-retro/pull/45)
* Added placeholder logo + screenshots for website by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/47](https://github.com/Farama-Foundation/stable-retro/pull/47)
* Fix cores not copying to retro/cores in some cases (openai/retro#260) by @joohei in [https://github.com/Farama-Foundation/stable-retro/pull/46](https://github.com/Farama-Foundation/stable-retro/pull/46)
* Added support to handle emulator core debug logging by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/48](https://github.com/Farama-Foundation/stable-retro/pull/48)
* Sega Saturn emulator + Virtua Fighter 2 integration by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/49](https://github.com/Farama-Foundation/stable-retro/pull/49)
* Fix whitespace in README.md by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/50](https://github.com/Farama-Foundation/stable-retro/pull/50)
* Bump setuptools from 40.5.0 to 65.5.1 in /docker/linux/build_scripts by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/39](https://github.com/Farama-Foundation/stable-retro/pull/39)
* Bump pip from 18.1 to 21.1 in /docker/linux/build_scripts by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/41](https://github.com/Farama-Foundation/stable-retro/pull/41)
* Bump certifi from 2018.10.15 to 2022.12.7 in /docker/linux/build_scripts by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/42](https://github.com/Farama-Foundation/stable-retro/pull/42)
* Bump wheel from 0.31.1 to 0.38.1 in /docker/linux/build_scripts by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/40](https://github.com/Farama-Foundation/stable-retro/pull/40)
* Adapted build-publish-linux.yml from PettingZoo’s workflow by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/51](https://github.com/Farama-Foundation/stable-retro/pull/51)
* Update build-publish-linux.yml by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/52](https://github.com/Farama-Foundation/stable-retro/pull/52)
* Update build-publish-linux.yml by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/54](https://github.com/Farama-Foundation/stable-retro/pull/54)
* Update playback_movie.py to support gymnasium by @joohei in [https://github.com/Farama-Foundation/stable-retro/pull/53](https://github.com/Farama-Foundation/stable-retro/pull/53)
* Added support for Sega CD + Mortal Kombat 1 by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/55](https://github.com/Farama-Foundation/stable-retro/pull/55)
* Update README.md by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/58](https://github.com/Farama-Foundation/stable-retro/pull/58)
* Updated cmd line to build wheels in build-publish-linux.yml by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/59](https://github.com/Farama-Foundation/stable-retro/pull/59)
* Disable multi rewards by default in retro_env.py by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/61](https://github.com/Farama-Foundation/stable-retro/pull/61)
* Misc docs fixes by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/62](https://github.com/Farama-Foundation/stable-retro/pull/62)
* Remove link checker by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/63](https://github.com/Farama-Foundation/stable-retro/pull/63)
* Update NHL941on1 data.json to add position of full star by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/66](https://github.com/Farama-Foundation/stable-retro/pull/66)
* Temp fix segmentation fault when compiling integration tool by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/67](https://github.com/Farama-Foundation/stable-retro/pull/67)
* Update README.md to fix two typos by @joohei in [https://github.com/Farama-Foundation/stable-retro/pull/68](https://github.com/Farama-Foundation/stable-retro/pull/68)
* rename retro/VERSION to retro/VERSION.txt by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/69](https://github.com/Farama-Foundation/stable-retro/pull/69)
* add file extension to VERSION in package_data by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/71](https://github.com/Farama-Foundation/stable-retro/pull/71)
* Bulding manylinux wheels using cibuildwheel by @mwydmuch in [https://github.com/Farama-Foundation/stable-retro/pull/73](https://github.com/Farama-Foundation/stable-retro/pull/73)

### New Contributors

* @zbeucler2018 made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/6](https://github.com/Farama-Foundation/stable-retro/pull/6)
* @pseudo-rnd-thoughts made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/9](https://github.com/Farama-Foundation/stable-retro/pull/9)
* @onaclov2000 made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/12](https://github.com/Farama-Foundation/stable-retro/pull/12)
* @MatPoliquin made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/17](https://github.com/Farama-Foundation/stable-retro/pull/17)
* @mgoulao made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/27](https://github.com/Farama-Foundation/stable-retro/pull/27)
* @victorsevero made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/38](https://github.com/Farama-Foundation/stable-retro/pull/38)
* @elliottower made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/43](https://github.com/Farama-Foundation/stable-retro/pull/43)
* @joohei made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/46](https://github.com/Farama-Foundation/stable-retro/pull/46)
* @dependabot made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/39](https://github.com/Farama-Foundation/stable-retro/pull/39)
* @mwydmuch made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/73](https://github.com/Farama-Foundation/stable-retro/pull/73)

**Full Changelog**: [https://github.com/Farama-Foundation/stable-retro/compare/v0.9.0…v0.9.2](https://github.com/Farama-Foundation/stable-retro/compare/v0.9.0...v0.9.2)

## stable-retro v0.9.1

*Released on 2023-08-10 - [GitHub](https://github.com/Farama-Foundation/Stable-Retro/releases/tag/v0.9.1)*

### What’s Changed

* Add ci testing by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/6](https://github.com/Farama-Foundation/stable-retro/pull/6)
* Update testing CI by @pseudo-rnd-thoughts in [https://github.com/Farama-Foundation/stable-retro/pull/9](https://github.com/Farama-Foundation/stable-retro/pull/9)
* Ci fixes by @onaclov2000 in [https://github.com/Farama-Foundation/stable-retro/pull/12](https://github.com/Farama-Foundation/stable-retro/pull/12)
* Remove travis by @pseudo-rnd-thoughts in [https://github.com/Farama-Foundation/stable-retro/pull/10](https://github.com/Farama-Foundation/stable-retro/pull/10)
* Update setup.py by @pseudo-rnd-thoughts in [https://github.com/Farama-Foundation/stable-retro/pull/11](https://github.com/Farama-Foundation/stable-retro/pull/11)
* Add c++ ci testing by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/16](https://github.com/Farama-Foundation/stable-retro/pull/16)
* windows 3.10 build capability by @onaclov2000 in [https://github.com/Farama-Foundation/stable-retro/pull/15](https://github.com/Farama-Foundation/stable-retro/pull/15)
* Added example in README.md by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/17](https://github.com/Farama-Foundation/stable-retro/pull/17)
* Remove Docker Gcp code. by @onaclov2000 in [https://github.com/Farama-Foundation/stable-retro/pull/20](https://github.com/Farama-Foundation/stable-retro/pull/20)
* Broken link checking by @onaclov2000 in [https://github.com/Farama-Foundation/stable-retro/pull/25](https://github.com/Farama-Foundation/stable-retro/pull/25)
* Update testing by @pseudo-rnd-thoughts in [https://github.com/Farama-Foundation/stable-retro/pull/14](https://github.com/Farama-Foundation/stable-retro/pull/14)
* Add farama style website by @pseudo-rnd-thoughts in [https://github.com/Farama-Foundation/stable-retro/pull/23](https://github.com/Farama-Foundation/stable-retro/pull/23)
* Updates to docs by @mgoulao in [https://github.com/Farama-Foundation/stable-retro/pull/27](https://github.com/Farama-Foundation/stable-retro/pull/27)
* Fix website build by @pseudo-rnd-thoughts in [https://github.com/Farama-Foundation/stable-retro/pull/28](https://github.com/Farama-Foundation/stable-retro/pull/28)
* Add extra data to Pong-Atari2600 by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/18](https://github.com/Farama-Foundation/stable-retro/pull/18)
* Remove /retro/cores as it’s a duplicate of /cores by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/30](https://github.com/Farama-Foundation/stable-retro/pull/30)
* Publish linux by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/31](https://github.com/Farama-Foundation/stable-retro/pull/31)
* Sega 32x emulator integration by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/32](https://github.com/Farama-Foundation/stable-retro/pull/32)
* Apple silicon support by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/34](https://github.com/Farama-Foundation/stable-retro/pull/34)
* Fixed CmakeLists.txt to build libzip again by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/35](https://github.com/Farama-Foundation/stable-retro/pull/35)
* Integrate MoonPatrol-Atari2600 by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/36](https://github.com/Farama-Foundation/stable-retro/pull/36)
* New pre-commit hooks by @victorsevero in [https://github.com/Farama-Foundation/stable-retro/pull/38](https://github.com/Farama-Foundation/stable-retro/pull/38)
* Fix installation with git via pip by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/37](https://github.com/Farama-Foundation/stable-retro/pull/37)
* Add badges to match Gymnasium by @elliottower in [https://github.com/Farama-Foundation/stable-retro/pull/43](https://github.com/Farama-Foundation/stable-retro/pull/43)
* Fix docs version bug by @zbeucler2018 in [https://github.com/Farama-Foundation/stable-retro/pull/45](https://github.com/Farama-Foundation/stable-retro/pull/45)
* Added placeholder logo + screenshots for website by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/47](https://github.com/Farama-Foundation/stable-retro/pull/47)
* Fix cores not copying to retro/cores in some cases (openai/retro#260) by @joohei in [https://github.com/Farama-Foundation/stable-retro/pull/46](https://github.com/Farama-Foundation/stable-retro/pull/46)
* Added support to handle emulator core debug logging by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/48](https://github.com/Farama-Foundation/stable-retro/pull/48)
* Sega Saturn emulator + Virtua Fighter 2 integration by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/49](https://github.com/Farama-Foundation/stable-retro/pull/49)
* Fix whitespace in README.md by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/50](https://github.com/Farama-Foundation/stable-retro/pull/50)
* Bump setuptools from 40.5.0 to 65.5.1 in /docker/linux/build_scripts by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/39](https://github.com/Farama-Foundation/stable-retro/pull/39)
* Bump pip from 18.1 to 21.1 in /docker/linux/build_scripts by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/41](https://github.com/Farama-Foundation/stable-retro/pull/41)
* Bump certifi from 2018.10.15 to 2022.12.7 in /docker/linux/build_scripts by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/42](https://github.com/Farama-Foundation/stable-retro/pull/42)
* Bump wheel from 0.31.1 to 0.38.1 in /docker/linux/build_scripts by @dependabot in [https://github.com/Farama-Foundation/stable-retro/pull/40](https://github.com/Farama-Foundation/stable-retro/pull/40)
* Adapted build-publish-linux.yml from PettingZoo’s workflow by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/51](https://github.com/Farama-Foundation/stable-retro/pull/51)
* Update build-publish-linux.yml by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/52](https://github.com/Farama-Foundation/stable-retro/pull/52)
* Update build-publish-linux.yml by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/54](https://github.com/Farama-Foundation/stable-retro/pull/54)
* Update playback_movie.py to support gymnasium by @joohei in [https://github.com/Farama-Foundation/stable-retro/pull/53](https://github.com/Farama-Foundation/stable-retro/pull/53)
* Added support for Sega CD + Mortal Kombat 1 by @MatPoliquin in [https://github.com/Farama-Foundation/stable-retro/pull/55](https://github.com/Farama-Foundation/stable-retro/pull/55)

### New Contributors

* @zbeucler2018 made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/6](https://github.com/Farama-Foundation/stable-retro/pull/6)
* @pseudo-rnd-thoughts made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/9](https://github.com/Farama-Foundation/stable-retro/pull/9)
* @onaclov2000 made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/12](https://github.com/Farama-Foundation/stable-retro/pull/12)
* @MatPoliquin made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/17](https://github.com/Farama-Foundation/stable-retro/pull/17)
* @mgoulao made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/27](https://github.com/Farama-Foundation/stable-retro/pull/27)
* @victorsevero made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/38](https://github.com/Farama-Foundation/stable-retro/pull/38)
* @elliottower made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/43](https://github.com/Farama-Foundation/stable-retro/pull/43)
* @joohei made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/46](https://github.com/Farama-Foundation/stable-retro/pull/46)
* @dependabot made their first contribution in [https://github.com/Farama-Foundation/stable-retro/pull/39](https://github.com/Farama-Foundation/stable-retro/pull/39)

**Full Changelog**: [https://github.com/Farama-Foundation/stable-retro/compare/v0.9.0…v0.9.1](https://github.com/Farama-Foundation/stable-retro/compare/v0.9.0...v0.9.1)
