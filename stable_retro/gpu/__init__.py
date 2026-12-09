"""Opt-in experimental GPU emulation. Importing this module needs no GPU runtime."""

from importlib import import_module
from importlib.util import find_spec

HIP_REASON = (
    "AMD/HIP is a stub; the implementation and hardware qualification are deferred"
)

# Must match the Python-facing contract in src/gpu/batch_cuda.h.
_GPU_ABI_VERSION = 1
_REPEAT_CHECKPOINT = 1 << 0
_AUDIO_MIX_TOGGLE = 1 << 1
_CUDA_RUNTIME = "stable_retro._gpu_cuda"
_CUDA_PLATFORMS = {
    "Atari2600": (
        "stable_retro._atari2600_cuda",
        "BUILD_GPU_ATARI2600",
        _REPEAT_CHECKPOINT,
    ),
    "GameBoy": ("stable_retro._gb_cuda", "BUILD_GPU_GB", _AUDIO_MIX_TOGGLE),
    "Nes": ("stable_retro._nes_cuda", "BUILD_GPU_NES", 0),
    "Genesis": ("stable_retro._genesis_cuda", "BUILD_GPU_GENESIS", 0),
}


def _check_cuda_abi(module, name, required_features, build_option):
    version = getattr(module, "gpu_abi_version", None)
    features = getattr(module, "gpu_features", None)
    if version != _GPU_ABI_VERSION:
        mismatch = f"expected GPU ABI {_GPU_ABI_VERSION}, found {version!r}"
    elif (
        type(features) is not int
        or features < 0
        or features & required_features != required_features
    ):
        mismatch = f"required GPU features {required_features:#x}, found {features!r}"
    else:
        return
    raise RuntimeError(
        f"Incompatible {name}: {mismatch}. Rebuild with -D{build_option}=ON.",
    )


def _load_cuda_modules(system, name):
    _, build_option, features = _CUDA_PLATFORMS[system]
    try:
        native = import_module(name)
        _check_cuda_abi(native, name, features, build_option)
        if not getattr(native, "game_backend_ready", False):
            raise NotImplementedError(
                f"The {system} CUDA whole-machine backend has not passed reference qualification",
            )
        runtime = import_module(_CUDA_RUNTIME)
        _check_cuda_abi(runtime, _CUDA_RUNTIME, 0, build_option)
    except (ImportError, OSError) as exc:
        raise RuntimeError(
            f"Cannot load the {system} CUDA backend and scenario runtime: {exc}. Rebuild with -D{build_option}=ON.",
        ) from exc
    return native, runtime


def _cuda_platform(system):
    module_name, build_option, _ = _CUDA_PLATFORMS[system]
    result = {
        "implemented": True,
        "available": False,
        "reason": f"Build with -D{build_option}=ON to enable the CUDA {system} prototype",
    }
    if find_spec(module_name) and find_spec(_CUDA_RUNTIME):
        try:
            native, _ = _load_cuda_modules(system, module_name)
            if system == "GameBoy" and not find_spec("wasmtime"):
                result["reason"] = "Game Boy CUDA state import requires wasmtime"
                return result
            result["available"] = native.device_count() > 0
            result["reason"] = "" if result["available"] else "No usable CUDA device"
        except NotImplementedError as exc:
            result["implemented"] = False
            result["reason"] = str(exc)
        except (ImportError, OSError, RuntimeError) as exc:
            result["reason"] = str(exc)
    return result


def capabilities():
    """Report each CUDA platform independently and the unimplemented HIP backend."""
    platforms = {system: _cuda_platform(system) for system in _CUDA_PLATFORMS}
    available = any(platform["available"] for platform in platforms.values())
    cuda = {
        "implemented": True,
        "available": available,
        "systems": [
            system for system, platform in platforms.items() if platform["implemented"]
        ],
        "platforms": platforms,
        "experimental": True,
        "reason": (
            ""
            if available
            else "; ".join(platform["reason"] for platform in platforms.values())
        ),
    }
    return {
        "cuda": cuda,
        "hip": {
            "implemented": False,
            "available": False,
            "systems": [],
            "reason": HIP_REASON,
        },
    }


def make_vec(game, num_envs, *, backend="cuda", **kwargs):
    """Create an explicit GPU batch, never falling back to CPU or another vendor."""
    if backend in ("hip", "amd"):
        raise NotImplementedError(HIP_REASON)
    if backend not in ("cuda", "gpu"):
        raise ValueError(f"Unknown GPU backend: {backend}")
    systems = {
        "BattleBull-GameBoy-v0": "GameBoy",
        "Berzerk-Atari2600-v0": "Atari2600",
        "Pong-Atari2600-v0": "Atari2600",
        "SuperMarioBros-Nes-v0": "Nes",
        "Airstriker-Genesis-v0": "Genesis",
        "MortalKombatII-Genesis-v0": "Genesis",
        "SonicTheHedgehog-Genesis-v0": "Genesis",
    }
    if game not in systems:
        raise NotImplementedError(
            f"Unsupported GPU game {game!r}. Supported games: {', '.join(systems)}",
        )
    capability = capabilities()["cuda"]["platforms"][systems[game]]
    if not capability["implemented"]:
        raise NotImplementedError(capability["reason"])
    if not capability["available"]:
        raise RuntimeError(capability["reason"])
    if systems[game] == "Atari2600":
        from stable_retro.gpu.atari2600 import Atari2600Batch

        return Atari2600Batch(game, num_envs, **kwargs)
    if systems[game] == "GameBoy":
        from stable_retro.gpu.gameboy import GameBoyBatch

        return GameBoyBatch(game, num_envs, **kwargs)
    if systems[game] == "Genesis":
        from stable_retro.gpu.genesis import GenesisBatch

        return GenesisBatch(game, num_envs, **kwargs)
    else:
        from stable_retro.gpu.batch import NesBatch

        return NesBatch(game, num_envs, **kwargs)


__all__ = ["capabilities", "make_vec"]
