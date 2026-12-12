import json
import os
import sys
from importlib import import_module
from importlib.util import find_spec
from types import SimpleNamespace

import numpy as np
import pytest

import stable_retro as retro
import stable_retro.gpu as gpu
from stable_retro.gpu import capabilities, genesis
from stable_retro.gpu.actions import action_table
from stable_retro.gpu.batch import DeviceArray
from stable_retro.gpu.scenario import ScenarioProgram


@pytest.fixture
def airstriker():
    game = "Airstriker-Genesis-v0"
    try:
        retro.data.get_romfile_path(game)
    except FileNotFoundError:
        if os.environ.get("STABLE_RETRO_REQUIRE_REFERENCE_ROMS") == "1":
            pytest.fail("Import Airstriker for Genesis reference acceptance")
        pytest.skip("Airstriker reference ROM is not imported")
    return game


def test_genesis_action_table_matches_cpu(airstriker):
    with retro.make(airstriker, render_mode="rgb_array") as cpu:
        table = action_table("Genesis", filtered=True)
        expected = np.array(
            [cpu.data.filter_action(mask) for mask in range(4096)],
            dtype=np.uint16,
        )
        np.testing.assert_array_equal(table, expected)
        np.testing.assert_array_equal(
            action_table("Genesis", filtered=False),
            np.arange(4096, dtype=np.uint16),
        )


@pytest.mark.parametrize("reverse", [False, True])
def test_duplicate_action_group_masks_match_cpu(airstriker, tmp_path, reverse):
    groups = [[["A"], ["B"]], [["A", "B"]]]
    if reverse:
        groups.reverse()
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps({"actions": groups}))
    with retro.make(airstriker, scenario=str(path), render_mode="rgb_array") as cpu:
        masks = np.arange(1 << cpu.num_buttons, dtype=np.uint16)
        expected = [cpu.data.filter_action(int(mask)) for mask in masks]
        np.testing.assert_array_equal(
            action_table("Genesis", True, groups=groups),
            expected,
        )
        np.testing.assert_array_equal(
            action_table("Genesis", False, groups=groups),
            masks,
        )


def test_unqualified_genesis_cannot_start_emulation(airstriker, monkeypatch):
    monkeypatch.setattr(
        gpu,
        "import_module",
        lambda name: SimpleNamespace(
            game_backend_ready=False,
            gpu_abi_version=gpu._GPU_ABI_VERSION,
            gpu_features=0,
        ),
    )
    with pytest.raises(
        NotImplementedError,
        match="has not passed reference qualification",
    ):
        genesis.GenesisBatch(airstriker, 2)


@pytest.fixture
def cuda_runtime():
    if find_spec("stable_retro._gpu_cuda") is None:
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1":
            pytest.fail("Build the optional CUDA scenario runtime")
        pytest.skip("CUDA scenario runtime is not built")
    torch = (
        import_module("torch")
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1"
        else pytest.importorskip("torch")
    )
    if not torch.cuda.is_available():
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1":
            pytest.fail("A CUDA device is required")
        pytest.skip("No CUDA device")
    return import_module("stable_retro._gpu_cuda"), torch


@pytest.mark.parametrize("filtered", [False, True])
def test_genesis_device_action_filtering(cuda_runtime, filtered):
    runtime, torch = cuda_runtime
    table = action_table("Genesis", filtered)
    encoder = runtime.ActionEncoder(4096, table)
    for dtype in (torch.uint16, torch.int64):
        masks = torch.arange(4096, device="cuda", dtype=torch.int64).to(dtype)
        pointer = encoder.encode(masks)
        view = DeviceArray(encoder, pointer, (4096,), "<u2")
        result = torch.as_tensor(view, device="cuda")
        np.testing.assert_array_equal(result.cpu().numpy(), table)


def test_genesis_device_actions_reject_invalid_masks(cuda_runtime):
    runtime, torch = cuda_runtime
    encoder = runtime.ActionEncoder(2, action_table("Genesis", True))
    for values in ([0, -1], [0, 4096]):
        with pytest.raises(ValueError, match="unsupported button bits"):
            encoder.encode(torch.tensor(values, device="cuda", dtype=torch.int64))
    with pytest.raises(ValueError, match="contiguous"):
        encoder.encode(torch.zeros(4, device="cuda", dtype=torch.int64)[::2])
    with pytest.raises(ValueError, match="uint16 or int64"):
        encoder.encode(torch.zeros(2, device="cuda", dtype=torch.int32))


def test_genesis_cuda_scenarios_match_cpu_trace(airstriker, cuda_runtime):
    runtime, torch = cuda_runtime

    def load(name):
        with open(retro.data.get_file_path(airstriker, name)) as stream:
            return json.load(stream)

    program = ScenarioProgram(
        load("data.json"),
        load("scenario.json"),
        ram_base=0xFF0000,
        ram_size=65536,
    )
    scenario = runtime.ScenarioBatch(
        1,
        65536,
        program.variables,
        program.rewards,
        program.weights,
        program.done,
    )
    with retro.make(airstriker, render_mode="rgb_array") as cpu:

        def upload_ram():
            ram = cpu.get_ram()
            if sys.byteorder == "little":
                ram = ram.reshape(-1, 2)[:, ::-1].reshape(-1)
            return torch.tensor(ram[None], device="cuda")

        cpu.reset()
        scenario.evaluate(upload_ram(), np.ones(1, dtype=np.uint8))
        actions = np.zeros(cpu.num_buttons, dtype=np.uint8)
        scored = ended = False
        for frame in range(1800):
            actions[cpu.buttons.index("B")] = frame % 8 < 4
            actions[cpu.buttons.index("RIGHT")] = frame % 240 < 120
            actions[cpu.buttons.index("LEFT")] = frame % 240 >= 120
            _, reward, terminated, truncated, info = cpu.step(actions)
            scored |= reward > 0
            ended |= terminated
            scenario.evaluate(upload_ram())
            result = scenario.results()
            actual = dict(zip(program.names, result["values"][0]))
            assert actual == info, f"scenario values at frame {frame}"
            assert result["rewards"][0] == reward, f"reward at frame {frame}"
            assert bool(result["dones"][0]) == terminated
            assert not truncated
        assert scored and ended


@pytest.fixture
def genesis_reference(airstriker):
    capability = capabilities()["cuda"]["platforms"]["Genesis"]
    if not capability["available"]:
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1":
            pytest.fail(capability["reason"])
        pytest.skip(capability["reason"])
    return airstriker


def canonical_cpu_ram(cpu):
    ram = cpu.get_ram()
    if sys.byteorder == "little":
        ram = ram.reshape(-1, 2)[:, ::-1].reshape(-1)
    return ram


def test_interleaved_roms_keep_mutable_renderer_state_independent(genesis_reference):
    other_game = "MortalKombatII-Genesis-v0"
    try:
        retro.data.get_romfile_path(other_game)
    except FileNotFoundError:
        if os.environ.get("STABLE_RETRO_REQUIRE_REFERENCE_ROMS") == "1":
            raise
        pytest.skip("Import the MK2 reference ROM")
    with (
        retro.make(genesis_reference, render_mode="rgb_array") as cpu,
        retro.make_vec(genesis_reference, 1) as first,
        retro.make_vec(other_game, 1) as second,
    ):
        cpu.reset()
        first.reset()
        second.reset()
        actions = np.zeros((1, first.num_buttons), dtype=np.uint8)
        actions[0, first.buttons.index("B")] = 1
        for frame in range(12):
            second.step(np.zeros_like(actions))
            if frame % 3 == 0:
                second.reset()
            actions[0, first.buttons.index("RIGHT")] = frame % 2
            cpu.step(actions[0])
            first.step(actions)
            np.testing.assert_array_equal(first.get_ram()[0], canonical_cpu_ram(cpu))
            np.testing.assert_array_equal(first.render()[0], cpu.em.get_screen())


@pytest.mark.parametrize("trace", ["sweep-fire", "random", "noop"])
def test_genesis_public_reference_accuracy(genesis_reference, trace):
    frames = int(os.environ.get("STABLE_RETRO_GPU_REFERENCE_FRAMES", "1800"))
    rng = np.random.default_rng(7)
    with (
        retro.make(genesis_reference, render_mode="rgb_array") as cpu,
        retro.make_vec(
            genesis_reference,
            2,
        ) as gpu,
    ):
        cpu.reset()
        gpu.reset()
        scored = ended = False
        for frame in range(frames):
            np.testing.assert_array_equal(
                gpu.get_ram()[0],
                canonical_cpu_ram(cpu),
                err_msg=f"RAM at {frame}",
            )
            np.testing.assert_array_equal(
                gpu.render()[0],
                cpu.em.get_screen(),
                err_msg=f"RGB at {frame}",
            )
            actions = rng.integers(0, 2, (2, gpu.num_buttons), dtype=np.uint8)
            if trace == "sweep-fire":
                actions[0] = 0
                actions[0, gpu.buttons.index("B")] = frame % 8 < 4
                actions[0, gpu.buttons.index("RIGHT")] = frame % 240 < 120
                actions[0, gpu.buttons.index("LEFT")] = frame % 240 >= 120
            elif trace == "noop":
                actions[0] = 0
            _, reward, terminated, truncated, info = cpu.step(actions[0])
            _, rewards, terminations, truncations, infos = gpu.step(actions)
            assert (reward, terminated, truncated, info) == (
                rewards[0],
                terminations[0],
                truncations[0],
                infos[0],
            ), f"scenario at {frame}"
            scored |= reward > 0
            ended |= terminated
        if trace == "sweep-fire" and frames >= 1800:
            assert scored and ended
        before_ram, before_pixels = gpu.get_ram(), gpu.render()
        gpu.reset(mask=[0, 1])
        np.testing.assert_array_equal(gpu.get_ram()[0], before_ram[0])
        np.testing.assert_array_equal(gpu.render()[0], before_pixels[0])
        gpu.reset()
        cpu.reset()
        np.testing.assert_array_equal(gpu.get_ram()[0], canonical_cpu_ram(cpu))
        np.testing.assert_array_equal(gpu.render()[0], cpu.em.get_screen())


def test_genesis_snapshot_and_device_replay(genesis_reference, cuda_runtime):
    _, torch = cuda_runtime
    with retro.make_vec(genesis_reference, 2, obs_type=retro.Observations.IMAGE) as gpu:
        gpu.reset()
        state = gpu.get_state()
        actions = np.zeros((2, gpu.num_buttons), dtype=np.uint8)
        actions[0, [gpu.buttons.index("B"), gpu.buttons.index("RIGHT")]] = 1
        actions[1, gpu.buttons.index("LEFT")] = 1
        masks = np.sum(
            actions.astype(np.uint16)
            * (1 << np.arange(gpu.num_buttons, dtype=np.uint16)),
            axis=1,
            dtype=np.uint16,
        )
        device_masks = torch.tensor(masks.astype(np.int64), device="cuda")
        expected = [gpu.step(actions) for _ in range(30)]
        final_ram = gpu.get_ram()
        gpu.set_state(state)
        for frame, result in enumerate(expected):
            views = gpu.step_device(device_masks)
            image = torch.as_tensor(views["observations"], device="cuda")
            np.testing.assert_array_equal(
                image.cpu().numpy(),
                result[0],
                err_msg=f"frame {frame}",
            )
            scenario = gpu._scenario.results()
            np.testing.assert_array_equal(scenario["rewards"], result[1])
            np.testing.assert_array_equal(scenario["dones"], result[2])
        np.testing.assert_array_equal(gpu.get_ram(), final_ram)
        bad = {**state, "scenario": {**state["scenario"], "previous": b""}}
        with pytest.raises(ValueError, match="snapshot"):
            gpu.set_state(bad)
        np.testing.assert_array_equal(gpu.get_ram(), final_ram)
        retained = image.cpu().numpy()
        del views
        gpu.close()
        np.testing.assert_array_equal(image.cpu().numpy(), retained)


@pytest.mark.parametrize(
    "obs_type,policy",
    [(retro.Observations.RAM, "MlpPolicy"), (retro.Observations.IMAGE, "CnnPolicy")],
)
def test_genesis_sb3_cuda_smoke(genesis_reference, obs_type, policy):
    if os.environ.get("STABLE_RETRO_REQUIRE_SB3") == "1":
        sb3 = import_module("stable_baselines3")
    else:
        sb3 = pytest.importorskip("stable_baselines3")
    from stable_retro.gpu.sb3 import GpuVecEnv

    env = GpuVecEnv(
        retro.make_vec(genesis_reference, 2, obs_type=obs_type),
        max_episode_steps=3,
    )
    try:
        model = sb3.PPO(
            policy,
            env,
            n_steps=4,
            batch_size=4,
            n_epochs=1,
            device="cuda",
            policy_kwargs={"net_arch": [16]},
            seed=7,
        )
        model.learn(total_timesteps=8)
        assert model.num_timesteps == 8
        assert model._n_updates == 1
    finally:
        env.close()


def test_public_checkpoint_bytes_restore_legacy_arrays(airstriker, cuda_runtime):
    if not capabilities()["cuda"]["platforms"]["Genesis"]["available"]:
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1":
            pytest.fail("Build the Genesis CUDA backend")
        pytest.skip("Genesis CUDA backend unavailable")
    with retro.make_vec(airstriker, 2) as batch:
        batch.reset()
        checkpoint = batch.get_state()
        machine = checkpoint["machine"]
        assert isinstance(machine["pixels"], bytes)
        assert all(isinstance(field, bytes) for field in machine["fields"].values())
        legacy = dict(checkpoint, machine=batch._native.capture_state())
        actions = np.ones((2, batch.num_buttons), np.uint8)
        expected = batch.step(actions)
        for saved in (legacy, checkpoint):
            batch.set_state(saved)
            actual = batch.step(actions)
            for a, b in zip(actual[:4], expected[:4]):
                np.testing.assert_array_equal(a, b)
            assert actual[4] == expected[4]
        invalid = dict(machine, pixels=machine["pixels"][:-1])
        before = batch.render()
        with pytest.raises(ValueError, match="checkpoint array"):
            batch.set_state(dict(checkpoint, machine=invalid))
        np.testing.assert_array_equal(batch.render(), before)
