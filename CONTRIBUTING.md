# Stable Retro Contribution Guidelines

Stable Retro welcomes bug reports, bug fixes, documentation improvements, new features, game integrations, and emulator platform work. Open an issue before beginning a large feature or core integration so its design, licensing, and platform support can be discussed early.

## Issue reports

Use the relevant GitHub issue form and include:

- Operating system and architecture
- Python version
- Stable Retro version or git commit
- Emulator platform and core, when relevant
- Reproduction steps, expected behavior, and complete error output

Do not upload commercial ROMs, BIOS files, encryption keys, or other copyrighted assets to issues or pull requests.

## Development setup

On Debian or Ubuntu, install the native dependencies:

```bash
sudo apt-get update
sudo apt-get install -y cmake capnproto zlib1g-dev build-essential pkg-config libzip-dev libbz2-dev xvfb python3-opengl libgl1-mesa-dev libglu1-mesa-dev
```

Install Stable Retro and its development tools:

```bash
python -m pip install -e '.[dev]'
```

## Testing and style

Run Python tests with:

```bash
scripts/test-python.sh
```

Run native tests with:

```bash
CMAKE_BUILD_PARALLEL_LEVEL=2 scripts/test-cpp.sh
```

Run repository checks on changed files with:

```bash
python -m pre_commit run --files <changed-files>
```

Python is formatted and checked by the tools configured in `.pre-commit-config.yaml`.

### Checking C++ changes

On pull requests and pushes to `main`, CI checks formatting with the existing
`.clang-format` style and runs the Clang static analyzer, bugprone checks and
performance checks. Warnings fail CI. Neither check rewrites source files.

From the repository root, check formatting on any platform with Bash and Git.

```bash
python -m pip install clang-format==22.1.8
scripts/check-cpp.sh format
```

To reproduce the full analysis on Ubuntu 24.04, install the development
dependencies above plus the Qt 5 and hardware rendering headers.

```bash
sudo apt-get install -y qtbase5-dev libegl-dev libx11-dev
python -m pip install clang-tidy==22.1.8
scripts/check-cpp.sh tidy
```

Both checks use tracked C++ files in `src/` and `tests/`, including the Qt
editor and Python bindings. They exclude `cores/`, `third-party/`, the upstream
`src/libretro.h` and generated files. The tidy command uses CMake's compilation
database and checks project headers through the sources that include them.
`src/data-capnp.cpp` gets formatting only while CMake disables its target.

For one file, use `clang-format -i src/data.cpp` to apply the style and
`clang-tidy -p build/lint src/data.cpp` to repeat the analysis after setup.
The legacy `scripts/lint.sh` also rewrites Python files.

## Integration work

- For a new game integration, follow `docs/integration.md`.
- For a new emulator system or libretro core, account for licensing, host support, manifest mapping, packaging, native tests, and documentation. The repository workflow is captured in `.github/skills/add-emulator-platform/SKILL.md`.
- Test fixtures must be freely redistributable and include clear provenance.
