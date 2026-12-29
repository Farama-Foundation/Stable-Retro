import ctypes
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

import stable_retro as retro
import stable_retro.gpu as gpu
from stable_retro.gpu.scenario import ScenarioProgram


def test_hip_selection_does_not_load_cuda(monkeypatch):
    def unexpected_import(*args):
        pytest.fail("HIP stub tried to import a CUDA backend")

    monkeypatch.setattr(gpu, "import_module", unexpected_import)
    with pytest.raises(NotImplementedError, match="AMD/HIP is a stub"):
        retro.make_vec("Airstriker-Genesis-v0", 4, backend="hip")


def test_gpu_import_is_lazy_and_compatibility_alias_works():
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, stable_retro, retro.gpu; "
            "assert retro.gpu.make_vec is stable_retro.gpu.make_vec; "
            "assert 'stable_retro._atari2600_cuda' not in sys.modules; "
            "assert 'stable_retro._gb_cuda' not in sys.modules; "
            "assert 'wasmtime' not in sys.modules; "
            "assert 'stable_retro._nes_cuda' not in sys.modules; "
            "assert 'stable_retro._gpu_cuda' not in sys.modules; "
            "assert 'stable_retro._genesis_cuda' not in sys.modules; "
            "assert 'torch' not in sys.modules; "
            "assert 'stable_baselines3' not in sys.modules",
        ],
        check=True,
    )


def test_genesis_only_build_does_not_advertise_available_nes(monkeypatch):
    monkeypatch.setattr(
        gpu,
        "find_spec",
        lambda name: name in ("stable_retro._genesis_cuda", "stable_retro._gpu_cuda"),
    )
    monkeypatch.setattr(
        gpu,
        "import_module",
        lambda name: SimpleNamespace(
            gpu_abi_version=gpu._GPU_ABI_VERSION,
            gpu_features=0,
            game_backend_ready=True,
            device_count=lambda: 1,
        ),
    )
    capability = gpu.capabilities()["cuda"]
    assert capability["available"]
    assert capability["platforms"]["Genesis"]["available"]
    assert not capability["platforms"]["Nes"]["available"]
    with pytest.raises(RuntimeError, match="BUILD_GPU_NES"):
        gpu.make_vec("SuperMarioBros-Nes-v0", 2)


def test_atari_only_build_and_lazy_import(monkeypatch):
    monkeypatch.setattr(
        gpu,
        "find_spec",
        lambda name: name in ("stable_retro._atari2600_cuda", "stable_retro._gpu_cuda"),
    )
    monkeypatch.setattr(
        gpu,
        "import_module",
        lambda name: SimpleNamespace(
            gpu_abi_version=gpu._GPU_ABI_VERSION,
            gpu_features=gpu._REPEAT_CHECKPOINT,
            game_backend_ready=True,
            device_count=lambda: 1,
        ),
    )
    platforms = gpu.capabilities()["cuda"]["platforms"]
    assert {system for system, info in platforms.items() if info["available"]} == {
        "Atari2600",
    }


@pytest.mark.parametrize(
    "order",
    [
        ("_atari2600_cuda", "_nes_cuda", "_genesis_cuda"),
        ("_genesis_cuda", "_nes_cuda", "_atari2600_cuda"),
        ("_gb_cuda", "_atari2600_cuda", "_nes_cuda", "_genesis_cuda"),
        ("_genesis_cuda", "_nes_cuda", "_atari2600_cuda", "_gb_cuda"),
    ],
)
def test_stella_coexists_with_other_cores(order):
    if not all(gpu.find_spec("stable_retro." + name) for name in order):
        pytest.skip("Requires all selected CUDA emulators")
    subprocess.run(
        [
            sys.executable,
            "-c",
            "from stable_retro import "
            + ", ".join(order)
            + "; assert _atari2600_cuda.core == 'Stella'",
        ],
        check=True,
    )


@pytest.mark.parametrize(
    "system,game",
    [
        ("Nes", "SuperMarioBros-Nes-v0"),
        ("Genesis", "Airstriker-Genesis-v0"),
        ("Atari2600", "Pong-Atari2600-v0"),
        ("GameBoy", "BattleBull-GameBoy-v0"),
    ],
)
@pytest.mark.parametrize("stale_runtime", [False, True])
def test_incompatible_gpu_abi_requires_rebuild(
    monkeypatch,
    system,
    game,
    stale_runtime,
):
    name, build_option, features = gpu._CUDA_PLATFORMS[system]
    backend = SimpleNamespace(game_backend_ready=True, gpu_features=features)
    runtime = SimpleNamespace(gpu_abi_version=gpu._GPU_ABI_VERSION, gpu_features=0)
    if stale_runtime:
        backend.gpu_abi_version = gpu._GPU_ABI_VERSION
        runtime.gpu_abi_version += 1
    modules = {name: backend, gpu._CUDA_RUNTIME: runtime}
    monkeypatch.setattr(gpu, "find_spec", modules.get)
    monkeypatch.setattr(gpu, "import_module", modules.__getitem__)
    platform = gpu.capabilities()["cuda"]["platforms"][system]
    assert platform["implemented"] and not platform["available"]
    assert (gpu._CUDA_RUNTIME if stale_runtime else name) in platform["reason"]
    with pytest.raises(RuntimeError, match=f"Rebuild with -D{build_option}=ON"):
        gpu.make_vec(game, 2)


@pytest.mark.parametrize(
    ("system", "features"),
    [("Atari2600", 0), ("GameBoy", 0), ("GameBoy", gpu._AUDIO_MIX_TOGGLE)],
)
def test_missing_backend_feature_only_disables_that_backend(
    monkeypatch,
    system,
    features,
):
    name, build_option, _ = gpu._CUDA_PLATFORMS[system]
    module = SimpleNamespace(
        gpu_abi_version=gpu._GPU_ABI_VERSION,
        gpu_features=features,
        game_backend_ready=True,
        device_count=lambda: 1,
    )
    monkeypatch.setattr(
        gpu,
        "find_spec",
        lambda key: key in (name, "stable_retro._genesis_cuda", gpu._CUDA_RUNTIME),
    )
    monkeypatch.setattr(gpu, "import_module", lambda key: module)
    platforms = gpu.capabilities()["cuda"]["platforms"]
    assert platforms["Genesis"]["available"]
    assert not platforms[system]["available"]
    assert "required GPU features" in platforms[system]["reason"]
    assert build_option in platforms[system]["reason"]


@pytest.mark.parametrize(
    "modules",
    [("_nes_cuda", "_genesis_cuda"), ("_genesis_cuda", "_nes_cuda")],
)
def test_cuda_backends_can_coexist(modules):
    if not all(gpu.find_spec(f"stable_retro.{module}") for module in modules):
        pytest.skip("Both optional CUDA backends must be installed")
    subprocess.run(
        [
            sys.executable,
            "-c",
            f"from stable_retro import {modules[0]}, {modules[1]}; "
            "assert _nes_cuda.core == 'FCEUmm'; "
            "assert _genesis_cuda.game_backend_ready",
        ],
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("other", ["BattleBull-GameBoy-v0", "SuperMarioBros-Nes-v0"])
@pytest.mark.parametrize("genesis_first", [False, True])
def test_active_cuda_batches_preserve_stack(other, genesis_first):
    genesis = "Airstriker-Genesis-v0"
    first, second = (genesis, other) if genesis_first else (other, genesis)
    support = gpu.capabilities()["cuda"]["platforms"]
    for game in (first, second):
        platform = support[game.split("-")[1]]
        if not platform["available"]:
            if os.getenv("STABLE_RETRO_REQUIRE_CUDA") == "1":
                pytest.fail(platform["reason"])
            pytest.skip(platform["reason"])
        try:
            retro.data.get_romfile_path(game)
        except FileNotFoundError:
            if os.getenv("STABLE_RETRO_REQUIRE_REFERENCE_ROMS") == "1":
                raise
            pytest.skip(f"Import {game} for the coexistence test")

    driver = ctypes.CDLL("libcuda.so.1")

    def stack_size():
        size = ctypes.c_size_t()
        assert driver.cuCtxGetLimit(ctypes.byref(size), 0) == 0
        return size.value

    with retro.make_vec(first, 1) as a:
        a.reset()
        original = stack_size()
        assert original >= (16384 if genesis_first else 32768)
        with retro.make_vec(second, 1) as b:
            b.reset()
            assert stack_size() >= max(original, 32768)
            for _ in range(8):
                for batch in (a, b):
                    batch.step(np.zeros((1, batch.num_buttons), np.uint8))


def test_unqualified_genesis_factory_rejects_before_allocation(monkeypatch):
    monkeypatch.setattr(
        gpu,
        "find_spec",
        lambda name: name in ("stable_retro._genesis_cuda", "stable_retro._gpu_cuda"),
    )
    monkeypatch.setattr(
        gpu,
        "import_module",
        lambda name: SimpleNamespace(
            game_backend_ready=False,
            gpu_abi_version=gpu._GPU_ABI_VERSION,
            gpu_features=0,
        ),
    )
    with pytest.raises(NotImplementedError, match="reference qualification"):
        gpu.make_vec("Airstriker-Genesis-v0", 2)


@pytest.mark.parametrize(
    "game,base,size,assignments,expected",
    [
        (
            "SuperMarioBros-Nes-v0",
            0,
            2048,
            {1882: [255], 2013: [0, 1, 2, 3, 4, 5], 2040: [4, 0, 0]},
            {"lives": -1, "score": 12345, "time": 400},
        ),
        (
            "Airstriker-Genesis-v0",
            0xFF0000,
            65536,
            {16712270: [0, 1, 2, 3], 16712282: [0, 2], 16712294: [0, 1]},
            {"score": 66051, "lives": 2, "gameover": 1},
        ),
    ],
)
def test_reference_scenario_decoding(game, base, size, assignments, expected):
    def load(name):
        with open(retro.data.get_file_path(game, name)) as stream:
            return json.load(stream)

    program = ScenarioProgram(
        load("data.json"),
        load("scenario.json"),
        ram_base=base,
        ram_size=size,
    )
    ram = np.zeros((2, size), dtype=np.uint8)
    for address, value in assignments.items():
        ram[0, address - base : address - base + len(value)] = value
    values = dict(zip(program.names, program.read(ram)[0]))
    assert {name: int(values[name]) for name in expected} == expected
    assert not program.read(ram)[1].any()


@pytest.mark.parametrize(
    "scenario",
    [
        {"scripts": ["scenario.lua"]},
        {"reward": {"script": "reward"}},
        {"done": {"script": "done"}},
        {"done": {"nodes": {"nested": {"script": "done"}}}},
        {"reward": {"variables": {"value": {"op": "unknown"}}}},
        {"done": {"condition": "xor"}},
        {"reward": {"variables": {"missing": {"reward": 1}}}},
        {"reward": {"time": {"reward": float("nan")}}},
        {"actions": []},
    ],
)
def test_unsupported_scenarios_fail_explicitly(scenario):
    with pytest.raises(ValueError):
        ScenarioProgram(
            {"info": {"value": {"address": 0, "type": "|u1"}}},
            scenario,
            ram_base=0,
            ram_size=2048,
        )


@pytest.mark.parametrize(
    "dtype,address",
    [(">u8", 0), ("|u2", 0), ("|u1", 2048), (">u4", -1)],
)
def test_unsupported_memory_layouts_fail(dtype, address):
    with pytest.raises(ValueError):
        ScenarioProgram(
            {"info": {"value": {"address": address, "type": dtype}}},
            {},
            ram_base=0,
            ram_size=2048,
        )
