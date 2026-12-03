"""Opt-in experimental GPU emulation. Importing this module needs no GPU runtime."""

from importlib import import_module
from importlib.util import find_spec

HIP_REASON = (
    "AMD/HIP is a stub; the implementation and hardware qualification are deferred"
)


def _cuda_platform(system, module_name, build_option):
    result = {
        "implemented": True,
        "available": False,
        "reason": f"Build with -D{build_option}=ON to enable the CUDA {system} prototype",
    }
    if find_spec(module_name) and find_spec("stable_retro._gpu_cuda"):
        try:
            native = import_module(module_name)
            if system == "Nes" and (
                getattr(native, "core", None) != "FCEUmm"
                or not hasattr(native, "Batch")
            ):
                result["reason"] = (
                    "Rebuild with -DBUILD_GPU_NES=ON for the FCEUmm CUDA backend"
                )
                return result
            if system in ("Atari2600", "GameBoy", "Genesis") and not getattr(
                native,
                "game_backend_ready",
                False,
            ):
                result["implemented"] = False
                result["reason"] = (
                    f"The {system} CUDA whole-machine backend has not passed reference qualification"
                )
                return result
            if system == "GameBoy" and not find_spec("wasmtime"):
                result["reason"] = "Game Boy CUDA state import requires wasmtime"
                return result
            result["available"] = native.device_count() > 0
            result["reason"] = "" if result["available"] else "No usable CUDA device"
        except (ImportError, OSError, RuntimeError) as exc:
            result["reason"] = str(exc)
    return result


def capabilities():
    """Report each CUDA platform independently and the unimplemented HIP backend."""
    platforms = {
        "Atari2600": _cuda_platform(
            "Atari2600",
            "stable_retro._atari2600_cuda",
            "BUILD_GPU_ATARI2600",
        ),
        "GameBoy": _cuda_platform("GameBoy", "stable_retro._gb_cuda", "BUILD_GPU_GB"),
        "Nes": _cuda_platform("Nes", "stable_retro._nes_cuda", "BUILD_GPU_NES"),
        "Genesis": _cuda_platform(
            "Genesis",
            "stable_retro._genesis_cuda",
            "BUILD_GPU_GENESIS",
        ),
    }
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
