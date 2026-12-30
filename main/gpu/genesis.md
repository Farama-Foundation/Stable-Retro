# Genesis (Genesis Plus GX)

Airstriker is bundled with Stable Retro. For Mortal Kombat II or Sonic the
Hedgehog, import the matching cartridge. Genesis Plus GX has a **non-commercial
license**. [Importing ROMs](../getting_started.md#importing-roms) · [Core license](https://github.com/Farama-Foundation/Stable-Retro/blob/main/cores/genesis/LICENSE.txt)

| Game ID                       | Supported starting states   | Default              |
|-------------------------------|-----------------------------|----------------------|
| `Airstriker-Genesis-v0`       | One                         | `Level1`             |
| `MortalKombatII-Genesis-v0`   | All 35 bundled states       | `Level1.JaxVsBaraka` |
| `SonicTheHedgehog-Genesis-v0` | All 17 bundled states       | `GreenHillZone.Act1` |

The MK2 state ending in `.2P` accepts input for player one. Sonic’s default
JSON scenario rewards score increases and ends at zero lives. Its `contest`
and `xpos` scenarios use Lua and run on the CPU backend.

## Build and run Airstriker

Build from the repository root on Linux x86-64 with the
[CUDA build prerequisites](../gpu_emulation.md#build). Set the Genesis
architecture to your GPU’s numeric compute capability (`89` for 8.9).

```sh
CMAKE_ARGS="-DBUILD_GPU_GENESIS=ON -DSTABLE_RETRO_GENESIS_CUDA_ARCH=89" \
  python -m pip install -e .
```

The CUDA batch exposes 64 KiB of work RAM at `0xff0000` in Genesis bus order
(big-endian). The CPU core exposes its backing words in host byte order.
Swap each pair before comparing CPU and CUDA RAM on Linux x86-64.

```python
import numpy as np
import stable_retro as retro

game = "Airstriker-Genesis-v0"
with retro.make(game, render_mode="rgb_array") as cpu, retro.make_vec(game, 1) as batch:
    cpu.reset()
    ram, _ = batch.reset()
    cpu_bus_ram = cpu.get_ram().reshape(-1, 2)[:, ::-1].reshape(-1)
    np.testing.assert_array_equal(ram[0], cpu_bus_ram)
```

## State and reference tests

A CUDA thread advances the 68000, Z80, video processor and sound-chip clocks
for one console. The cartridge and renderer lookup tables are shared.
Work RAM, VRAM, palette and decoded tile cache belong to each console. On
reset the public API loads the selected state and advances one neutral frame.

GPU checkpoints identify the ROM, starting state, batch size and machine
layout. The loader accepts named NumPy arrays and byte strings for the current
layout. Snapshots from builds that stored renderer tables inside each console
require a fresh start from the original game state.

If a console reports an emulation fault, the Python batch raises an error with
its index and fault code. The generated `cores/gpu/genesis/build/machine_inventory.json`
maps unsupported-function codes to the core entry points that triggered them.

Run the Airstriker comparisons with pytest from the repository root.

```sh
STABLE_RETRO_REQUIRE_CUDA=1 STABLE_RETRO_REQUIRE_REFERENCE_ROMS=1 \
  scripts/test-python.sh -q tests/test_python/test_gpu_genesis_cuda.py
```

For cartridge-specific changes, `test_gpu_mk2.py` and `test_gpu_sonic.py` in
`tests/test_python/` exercise every listed start. The separate
`test_gpu_genesis_cpu.py` checks instruction results against the original 68000
and Z80 implementations. The regular Genesis build includes those diagnostics.
To build them on their own, configure CMake with `-DBUILD_GPU_GENESIS_PROBE=ON`
and build the `stable_retro_genesis_cuda_probe` target explicitly.
