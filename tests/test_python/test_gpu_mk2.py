import gzip
import json
import os
import sys
from importlib import import_module
from pathlib import Path

import numpy as np
import pytest

import stable_retro as retro
from stable_retro.gpu import capabilities
from stable_retro.gpu.actions import action_table
from stable_retro.gpu.genesis import REFERENCES, GenesisBatch


@pytest.fixture
def mk2():
    game = "MortalKombatII-Genesis-v0"
    try:
        retro.data.get_romfile_path(game)
    except FileNotFoundError:
        if os.environ.get("STABLE_RETRO_REQUIRE_REFERENCE_ROMS") == "1":
            pytest.fail("Import a locally owned MortalKombatII-Genesis-v0 ROM")
        pytest.skip("Local Genesis Mortal Kombat II ROM is unavailable")
    return game


@pytest.fixture
def mk2_cuda(mk2):
    capability = capabilities()["cuda"]["platforms"]["Genesis"]
    if not capability["available"]:
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1":
            pytest.fail(capability["reason"])
        pytest.skip(capability["reason"])
    return mk2


def test_mk2_scenario_actions_match_cpu(mk2):
    with open(retro.data.get_file_path(mk2, "scenario.json")) as stream:
        groups = json.load(stream)["actions"]
    with retro.make(mk2, render_mode="rgb_array") as cpu:
        actual = action_table("Genesis", True, groups=groups)
        expected = [cpu.data.filter_action(mask) for mask in range(4096)]
        np.testing.assert_array_equal(actual, expected)
        assert actual[1 << cpu.buttons.index("START")] != 0
        assert (
            actual[(1 << cpu.buttons.index("A")) | (1 << cpu.buttons.index("B"))] == 0
        )
        np.testing.assert_array_equal(
            action_table("Genesis", False, groups=groups),
            np.arange(4096, dtype=np.uint16),
        )


@pytest.mark.parametrize("groups", [None, [], [None], [[["B", "B"]]], [[["FIRE"]]]])
def test_invalid_custom_action_groups_are_rejected(groups):
    with pytest.raises(ValueError, match="action|Action"):
        action_table("Genesis", False, groups=groups)


@pytest.mark.parametrize("crop", [[8, 8, 224, 208], [0, 0, 0], [False, 0, 0, 0], None])
def test_mk2_unsupported_crop_is_not_silently_ignored(mk2, tmp_path, crop):
    with open(retro.data.get_file_path(mk2, "scenario.json")) as stream:
        scenario = json.load(stream)
    scenario["crop"] = crop
    path = tmp_path / "cropped.json"
    path.write_text(json.dumps(scenario))
    with pytest.raises(NotImplementedError, match="no-op crop"):
        GenesisBatch(mk2, 1, scenario=str(path))


def canonical_ram(cpu):
    ram = cpu.get_ram()
    if sys.byteorder == "little":
        ram = ram.reshape(-1, 2)[:, ::-1].reshape(-1)
    return ram


@pytest.mark.parametrize(
    "state_name",
    sorted(REFERENCES["MortalKombatII-Genesis-v0"]["states"]),
)
def test_mk2_all_starting_states_match_cpu(mk2_cuda, state_name):
    frames = int(os.environ.get("STABLE_RETRO_GPU_STATE_REFERENCE_FRAMES", "300"))
    rng = np.random.default_rng(41)
    with (
        retro.make(mk2_cuda, state=state_name, render_mode="rgb_array") as cpu,
        retro.make_vec(mk2_cuda, 2, state=state_name + ".state") as gpu,
    ):
        cpu.reset()
        gpu.reset()
        np.testing.assert_array_equal(gpu.get_ram()[0], canonical_ram(cpu))
        np.testing.assert_array_equal(gpu.render()[0], cpu.em.get_screen())
        info = cpu.data.lookup_all()
        for frame in range(frames):
            actions = rng.integers(0, 2, (2, gpu.num_buttons), dtype=np.uint8)
            actions[:, gpu.buttons.index("START")] = 0
            if frame < 30:
                actions[0] = 0
            elif frame % 120 < 90:
                actions[0] = 0
                delta = info["enemy_x_position"] - info["x_position"]
                direction = (
                    "DOWN" if abs(delta) <= 35 else ("RIGHT" if delta > 0 else "LEFT")
                )
                actions[0, gpu.buttons.index(direction)] = 1
                button = ("A", "B", "C")[frame // 40 % 3]
                actions[0, gpu.buttons.index(button)] = frame % 10 < 5
            checkpoint = gpu.get_state() if frame == frames // 2 else None
            _, reward, terminated, truncated, info = cpu.step(actions[0])
            actual = gpu.step(actions)
            if checkpoint is not None:
                pixels = gpu.render()
                gpu.set_state(checkpoint)
                replay = gpu.step(actions)
                for expected, value in zip(actual[:4], replay[:4]):
                    np.testing.assert_array_equal(value, expected)
                assert replay[4] == actual[4]
                np.testing.assert_array_equal(gpu.render(), pixels)
            np.testing.assert_array_equal(
                actual[0][0],
                canonical_ram(cpu),
                err_msg=f"RAM at {frame}",
            )
            np.testing.assert_array_equal(
                gpu.render()[0],
                cpu.em.get_screen(),
                err_msg=f"RGB at {frame}",
            )
            assert (reward, terminated, truncated, info) == (
                actual[1][0],
                actual[2][0],
                actual[3][0],
                actual[4][0],
            ), f"scenario at {frame}"
        ram, pixels = gpu.get_ram(), gpu.render()
        gpu.reset(mask=[0, 1])
        np.testing.assert_array_equal(gpu.get_ram()[0], ram[0])
        np.testing.assert_array_equal(gpu.render()[0], pixels[0])
        cpu.reset()
        np.testing.assert_array_equal(gpu.get_ram()[1], canonical_ram(cpu))
        np.testing.assert_array_equal(gpu.render()[1], cpu.em.get_screen())


@pytest.mark.parametrize(
    "state",
    ["Unknown", "../Level1.JaxVsBaraka", retro.State.NONE],
)
def test_mk2_rejects_unqualified_starting_states(mk2, state):
    with pytest.raises(
        NotImplementedError,
        match="qualified reference starting states",
    ):
        GenesisBatch(mk2, 1, state=state)


def test_mk2_rejects_modified_starting_state(mk2_cuda, monkeypatch, tmp_path):
    state_name = "Level1.JaxVsLiuKang"
    state = bytearray(
        gzip.decompress(
            Path(
                retro.data.get_file_path(mk2_cuda, state_name + ".state"),
            ).read_bytes(),
        ),
    )
    state[-1] ^= 1
    changed = tmp_path / "changed.state"
    changed.write_bytes(gzip.compress(state))
    get_file = retro.data.get_file_path
    monkeypatch.setattr(
        retro.data,
        "get_file_path",
        lambda game, name, inttype=retro.data.Integrations.DEFAULT: (
            str(changed)
            if name == state_name + ".state"
            else get_file(game, name, inttype)
        ),
    )
    with pytest.raises(NotImplementedError, match="unchanged reference"):
        GenesisBatch(mk2_cuda, 1, state=state_name)
    native = import_module("stable_retro._genesis_cuda")
    rom = Path(retro.data.get_romfile_path(mk2_cuda)).read_bytes()
    with pytest.raises(ValueError, match="ROM/state pair"):
        native.Batch(1, rom, bytes(state))


def test_mk2_snapshots_remain_bound_to_starting_state(mk2_cuda):
    with (
        retro.make_vec(mk2_cuda, 1, state="VeryEasy.LiuKang-15") as first,
        retro.make_vec(mk2_cuda, 1, state="LiuKangVsShaoKahn_VeryHard_15") as second,
    ):
        first.reset()
        second.reset()
        snapshot = first.get_state()
        ram, pixels = second.get_ram(), second.render()
        with pytest.raises(ValueError, match="configuration mismatch"):
            second.set_state(snapshot)
        with pytest.raises(ValueError, match="initial state"):
            second._native.restore_state(snapshot["machine"])
        np.testing.assert_array_equal(second.get_ram(), ram)
        np.testing.assert_array_equal(second.render(), pixels)


@pytest.mark.parametrize("trace", ["combat", "random", "noop"])
def test_mk2_reference_accuracy(mk2_cuda, trace):
    frames = int(os.environ.get("STABLE_RETRO_GPU_REFERENCE_FRAMES", "1000"))
    rng = np.random.default_rng(19)
    with (
        retro.make(mk2_cuda, render_mode="rgb_array") as cpu,
        retro.make_vec(
            mk2_cuda,
            2,
        ) as gpu,
    ):
        cpu.reset()
        gpu.reset()
        info = cpu.data.lookup_all()
        positive = negative = ended = False
        for frame in range(frames):
            np.testing.assert_array_equal(
                gpu.get_ram()[0],
                canonical_ram(cpu),
                err_msg=f"RAM at {frame}",
            )
            np.testing.assert_array_equal(
                gpu.render()[0],
                cpu.em.get_screen(),
                err_msg=f"RGB at {frame}",
            )
            actions = rng.integers(0, 2, (2, cpu.num_buttons), dtype=np.uint8)
            actions[:, cpu.buttons.index("START")] = 0
            if trace != "random":
                actions[0] = 0
            if trace == "combat":
                delta = info["enemy_x_position"] - info["x_position"]
                if abs(delta) > 35:
                    actions[0, cpu.buttons.index("RIGHT" if delta > 0 else "LEFT")] = 1
                else:
                    actions[0, cpu.buttons.index("DOWN")] = 1
                actions[0, cpu.buttons.index("B")] = frame % 10 < 5
            _, reward, terminated, truncated, info = cpu.step(actions[0])
            _, rewards, terminations, truncations, infos = gpu.step(actions)
            assert (reward, terminated, truncated, info) == (
                rewards[0],
                terminations[0],
                truncations[0],
                infos[0],
            ), f"scenario at {frame}"
            positive |= reward > 0
            negative |= reward < 0
            ended |= terminated
        if trace == "combat" and frames >= 1000:
            assert positive and negative and ended
        if trace == "noop" and frames >= 1000:
            assert negative and ended
        np.testing.assert_array_equal(gpu.get_ram()[0], canonical_ram(cpu))
        np.testing.assert_array_equal(gpu.render()[0], cpu.em.get_screen())
        ram, pixels = gpu.get_ram(), gpu.render()
        gpu.reset(mask=[0, 1])
        np.testing.assert_array_equal(gpu.get_ram()[0], ram[0])
        np.testing.assert_array_equal(gpu.render()[0], pixels[0])
        cpu.reset()
        gpu.reset()
        np.testing.assert_array_equal(gpu.get_ram()[0], canonical_ram(cpu))
        np.testing.assert_array_equal(gpu.render()[0], cpu.em.get_screen())


def test_mk2_device_replay_and_reference_bound_snapshots(mk2_cuda):
    torch = (
        import_module("torch")
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1"
        else pytest.importorskip("torch")
    )
    with retro.make_vec(mk2_cuda, 2) as gpu:
        gpu.reset()
        state = gpu.get_state()
        actions = np.zeros((2, gpu.num_buttons), dtype=np.uint8)
        actions[0, [gpu.buttons.index("RIGHT"), gpu.buttons.index("C")]] = 1
        actions[1, [gpu.buttons.index("DOWN"), gpu.buttons.index("B")]] = 1
        masks = np.sum(
            actions.astype(np.uint16)
            * (1 << np.arange(gpu.num_buttons, dtype=np.uint16)),
            axis=1,
            dtype=np.uint16,
        )
        device_actions = torch.tensor(masks.astype(np.int64), device="cuda")
        expected = [gpu.step(actions) for _ in range(30)]
        expected_pixels = gpu.render()
        gpu.set_state(state)
        for result in expected:
            views = gpu.step_device(device_actions)
            np.testing.assert_array_equal(gpu.get_ram(), result[0])
            rewards = torch.as_tensor(views["rewards"], device="cuda").cpu().numpy()
            np.testing.assert_array_equal(rewards, result[1])
        np.testing.assert_array_equal(gpu.render(), expected_pixels)

        wrong = {
            **state,
            "machine": {**state["machine"], "rom_sha256": "wrong"},
        }
        with pytest.raises(ValueError, match="ROM"):
            gpu.set_state(wrong)
        np.testing.assert_array_equal(gpu.render(), expected_pixels)
        with pytest.raises(ValueError, match="mismatch"):
            gpu.set_state(
                {**state, "metadata": {**state["metadata"], "rom_sha1": "wrong"}},
            )

        try:
            retro.data.get_romfile_path("Airstriker-Genesis-v0")
        except FileNotFoundError:
            if os.environ.get("STABLE_RETRO_REQUIRE_REFERENCE_ROMS") == "1":
                pytest.fail("Airstriker is required for the cross-ROM snapshot check")
            pytest.skip("Airstriker reference ROM is unavailable")
        with retro.make_vec("Airstriker-Genesis-v0", 2) as airstriker:
            airstriker.reset()
            foreign = airstriker.get_state()
            with pytest.raises(ValueError, match="mismatch"):
                gpu.set_state(foreign)
            with pytest.raises(ValueError, match="ROM"):
                gpu._native.restore_state(foreign["machine"])

        native = import_module("stable_retro._genesis_cuda")
        rom = Path(retro.data.get_romfile_path(mk2_cuda)).read_bytes()
        foreign_state = gzip.decompress(
            Path(
                retro.data.get_file_path("Airstriker-Genesis-v0", "Level1.state"),
            ).read_bytes(),
        )
        with pytest.raises(ValueError, match="ROM/state"):
            native.Batch(1, rom, foreign_state)


@pytest.mark.parametrize(
    "obs_type,policy",
    [(retro.Observations.RAM, "MlpPolicy"), (retro.Observations.IMAGE, "CnnPolicy")],
)
def test_mk2_sb3_cuda_smoke(mk2_cuda, obs_type, policy):
    if os.environ.get("STABLE_RETRO_REQUIRE_SB3") == "1":
        sb3 = import_module("stable_baselines3")
    else:
        sb3 = pytest.importorskip("stable_baselines3")
    from stable_retro.gpu.sb3 import GpuVecEnv

    env = GpuVecEnv(
        retro.make_vec(mk2_cuda, 2, obs_type=obs_type),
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
            seed=19,
        )
        model.learn(total_timesteps=8)
        assert model.num_timesteps == 8
        assert model._n_updates == 1
    finally:
        env.close()
