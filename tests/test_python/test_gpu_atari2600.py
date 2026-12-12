import gzip
import hashlib
import importlib.util
import json
import os
import pickle
import subprocess
import sys
import sysconfig
from pathlib import Path

import numpy as np
import pytest

import stable_retro as retro
from stable_retro.gpu import capabilities
from stable_retro.gpu.scenario import ScenarioProgram

GAME = "Pong-Atari2600-v0"
BERZERK = "Berzerk-Atari2600-v0"
INFO = ("ball_x", "ball_y", "p1_pos", "p2_pos", "score1", "score2")


def reference_rom(game):
    try:
        return Path(retro.data.get_romfile_path(game))
    except FileNotFoundError:
        if os.environ.get("STABLE_RETRO_REQUIRE_REFERENCE_ROMS") == "1":
            raise
        pytest.skip(f"Import the {game} reference ROM")


@pytest.fixture(scope="module")
def pong_rom():
    return reference_rom(GAME)


@pytest.fixture(scope="module")
def atari_cuda():
    if not capabilities()["cuda"]["platforms"]["Atari2600"]["available"]:
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1":
            pytest.fail("Build the Atari 2600 CUDA machine")
        pytest.skip("Atari 2600 CUDA machine unavailable")


@pytest.fixture(scope="module")
def pong(pong_rom, atari_cuda):
    return GAME


def test_pong_cpu_paddle_wiring(pong_rom):
    # Both physical paddles on the left port use the first joypad's input bits.
    with retro.make(GAME, state="Start.2P", players=2, render_mode="rgb_array") as cpu:

        def positions(button=None):
            cpu.reset()
            action = np.zeros(2 * cpu.num_buttons, np.uint8)
            if button:
                action[cpu.buttons.index(button)] = 1
            for _ in range(30):
                _, _, _, _, info = cpu.step(action)
            return info["p1_pos"], info["p2_pos"]

        center = positions()
        up, down, left, right = (
            positions(name) for name in ("UP", "DOWN", "LEFT", "RIGHT")
        )
        assert up[0] != center[0] != down[0] and up[1] == center[1] == down[1]
        assert left[1] != center[1] != right[1] and left[0] == center[0] == right[0]

    from stable_retro.gpu.atari2600 import Atari2600Batch

    with pytest.raises(
        NotImplementedError,
        match="qualified reference starting states",
    ):
        Atari2600Batch(GAME, 1, state="Start.2P")


def test_pong_player_reward_compilation():
    def config(name):
        return json.loads(Path(retro.data.get_file_path(GAME, name)).read_text())

    scenario = config("scenario.json")
    data = config("data.json")
    program = ScenarioProgram(data, scenario, ram_base=128, ram_size=128)
    scalar = ScenarioProgram(
        data,
        {"reward": scenario["rewards"][0], "done": scenario["done"]},
        ram_base=128,
        ram_size=128,
    )
    assert program.sha256 == scalar.sha256
    with pytest.raises(ValueError, match="script"):
        ScenarioProgram(
            data,
            {"rewards": [{}, {"script": "score"}]},
            ram_base=128,
            ram_size=128,
        )


def reference_actions(frames):
    actions = np.zeros((frames, 3, 8), dtype=np.uint8)
    for i in range(frames):
        phase = (i // 32) % 4
        actions[i, 1, 4:6] = (phase == 0, phase == 2)
    rng = np.random.default_rng(119)
    for i in range(0, frames, 12):
        direction = rng.integers(3)
        actions[i : i + 12, 2, 4:6] = (direction == 1, direction == 2)
        actions[i : i + 12, 2, 0] = rng.integers(2)

    return actions


def berzerk_actions(frames):
    actions = np.zeros((frames, 3, 8), dtype=np.uint8)
    rng = np.random.default_rng(119)
    for i in range(frames):
        actions[i, 1, 0] = i % 12 < 6
        actions[i, 1, 4 + (i // 32) % 4] = 1
    for i in range(0, frames, 12):
        direction = rng.integers(9)
        actions[i : i + 12, 2, 0] = rng.integers(2)
        actions[i : i + 12, 2, 4:] = (
            direction // 3 == 1,
            direction // 3 == 2,
            direction % 3 == 1,
            direction % 3 == 2,
        )
    return actions


def test_pong_frame_parity(pong):
    exact_frame_parity(
        pong,
        reference_actions(10_000),
        INFO,
        [[7855], [4757, 8300], [3618, 7651]],
    )


def test_berzerk_frame_parity(atari_cuda):
    reference_rom(BERZERK)
    exact_frame_parity(
        BERZERK,
        berzerk_actions(3000),
        ("score", "lives"),
        [[1999], [717, 1351, 1997, 2637], [1628, 2409]],
    )


def exact_frame_parity(game, actions, info_keys, expected_ends):
    # Retain each CPU frame's digest to compare every pixel across all three lanes.
    frames = len(actions)
    rewards = np.zeros((frames, 3), np.float32)
    ends = np.zeros((frames, 3), bool)
    ram = np.empty((frames, 3, 128), np.uint8)
    pixels = [[None] * 3 for _ in range(frames)]
    values = np.empty((frames, 3, len(info_keys)), np.int64)
    for lane in range(3):
        with retro.make(game, state="Start", render_mode="rgb_array") as cpu:
            first_rgb, _ = cpu.reset()
            first_ram = cpu.get_ram()
            for i in range(frames):
                rgb, rewards[i, lane], done, truncated, info = cpu.step(
                    actions[i, lane],
                )
                assert not truncated
                ends[i, lane] = done
                ram[i, lane] = cpu.get_ram()
                pixels[i][lane] = hashlib.sha256(rgb).digest()
                values[i, lane] = [info[k] for k in info_keys]
                if done:
                    cpu.reset()
    assert [list(np.flatnonzero(col) + 1) for col in ends.T] == expected_ends
    if game == GAME:
        assert set(np.unique(rewards)) == {-1, 0, 1}
    else:
        assert rewards.max() > 0
        assert set(np.unique(values[:, :, 1])) == {-1, 0, 1, 2}
    try:
        import cv2
    except ImportError:
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1":
            raise
        cv2 = None
    from stable_retro._gpu_cuda import ImageProcessor

    gray = ImageProcessor(3, 210, 160) if cv2 is not None else None

    def check_gray(batch, rgb):
        if gray is None:
            return
        gray.process(batch._native.frames_device())
        expected = np.array(
            [
                cv2.resize(
                    cv2.cvtColor(img, cv2.COLOR_RGB2GRAY),
                    (84, 84),
                    interpolation=cv2.INTER_AREA,
                )
                for img in rgb
            ],
        )
        np.testing.assert_array_equal(gray.download()[..., 0], expected)

    with retro.make_vec(game, 3) as batch:
        batch.reset()
        assert (batch.render() == first_rgb).all() and (
            batch.get_ram() == first_ram
        ).all()
        check_gray(batch, batch.render())
        for i, act in enumerate(actions):
            actual, reward, done, truncated, info = batch.step(act)
            np.testing.assert_array_equal(actual, ram[i], err_msg=f"frame {i + 1}")
            rgb = batch.render()
            assert [hashlib.sha256(img).digest() for img in rgb] == pixels[i], i + 1
            np.testing.assert_array_equal(reward, rewards[i])
            np.testing.assert_array_equal(done, ends[i])
            assert not truncated.any()
            assert [[entry[k] for k in info_keys] for entry in info] == values[
                i
            ].tolist()
            if done.any() or reward.any():
                check_gray(batch, rgb)
            if i == 47:
                checkpoint = batch.get_state()
                batch.step(actions[i + 1])
                batch.set_state(checkpoint)
                np.testing.assert_array_equal(batch.render(), rgb)
                np.testing.assert_array_equal(batch.get_ram(), actual)
            if done.any():
                restored, _ = batch.reset(mask=done)
                for lane in range(3):
                    np.testing.assert_array_equal(
                        restored[lane],
                        first_ram if done[lane] else actual[lane],
                    )
                    np.testing.assert_array_equal(
                        batch.render()[lane],
                        first_rgb if done[lane] else rgb[lane],
                    )


def test_pong_both_winners_and_score_reset(pong):
    torch = pytest.importorskip("torch")
    from stable_retro._gpu_cuda import ScenarioBatch
    from stable_retro.gpu.atari2600 import Atari2600Batch

    with Atari2600Batch(pong, 2) as env:
        program = env.program
        runtime = ScenarioBatch(
            2,
            128,
            program.variables,
            program.rewards,
            program.weights,
            program.done,
        )
        memory = torch.zeros((2, 128), dtype=torch.uint8, device="cuda")
        memory[:, 13:15] = 20
        runtime.evaluate(memory, np.ones(2, np.uint8))
        memory[0, 13] = 21
        memory[1, 14] = 21
        runtime.evaluate(memory)
        result = runtime.results()
        np.testing.assert_array_equal(result["dones"], [1, 1])
        np.testing.assert_array_equal(result["rewards"], [-1, 1])
        memory[0] = 0
        runtime.evaluate(memory, np.array([1, 0], dtype=np.uint8))
        result = runtime.results()
        np.testing.assert_array_equal(result["rewards"], [0, 1])
        np.testing.assert_array_equal(result["dones"], [0, 1])


@pytest.mark.parametrize("count", [1, 33, 257])
def test_pong_batch_isolation(pong, count):
    with retro.make_vec(pong, count) as env:
        initial, _ = env.reset()
        rng = np.random.default_rng(13)
        for _ in range(5):
            result = env.step(rng.integers(2, size=(count, 8), dtype=np.uint8))
        mask = np.arange(count) % 2 == 0
        restored, _ = env.reset(mask=mask)
        np.testing.assert_array_equal(restored[mask], initial[mask])
        np.testing.assert_array_equal(restored[~mask], result[0][~mask])


@pytest.fixture(scope="module")
def stella_host(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("stella-host")
    # Build with the host C++ compiler; this check also runs on CPU-only Linux.
    if not sys.platform.startswith("linux"):
        pytest.skip("The Stella host diagnostic is qualified on Linux")
    root = Path(__file__).resolve().parents[2]
    port = root / "cores/gpu/atari2600"
    subprocess.run(
        [sys.executable, str(port / "generate_machine.py"), str(tmp_path)],
        check=True,
    )
    ext = tmp_path / ("_stella_reference" + sysconfig.get_config_var("EXT_SUFFIX"))
    subprocess.run(
        [
            "c++",
            "-std=c++14",
            "-O2",
            "-fwrapv",
            "-shared",
            "-fPIC",
            "-I" + sysconfig.get_path("include"),
            "-I" + str(root / "third-party/pybind11/include"),
            "-I" + str(tmp_path),
            str(port / "host.cpp"),
            "-o",
            str(ext),
        ],
        check=True,
    )
    spec = importlib.util.spec_from_file_location("_stella_reference", ext)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("game", [GAME, BERZERK])
def test_atari_host_oracle(stella_host, game):
    rom = reference_rom(game).read_bytes()
    legacy = gzip.decompress(
        Path(retro.data.get_file_path(game, "Start.state")).read_bytes(),
    )
    actions = reference_actions(10_000) if game == GAME else berzerk_actions(3000)
    with retro.make(game, state="Start", render_mode="rgb_array") as cpu:
        for trace in actions.transpose(1, 0, 2):

            def reset():
                rgb, _ = cpu.reset()
                host = stella_host.Machine(rom, legacy)
                host.step(0)
                np.testing.assert_array_equal(host.render(), rgb)
                assert host.ram() == cpu.get_ram().tobytes()
                return host

            host = reset()
            for i, action in enumerate(trace):
                rgb, _, done, _, _ = cpu.step(action)
                filtered = cpu.action_to_array(action)[0]
                host.step(sum(int(bit) << j for j, bit in enumerate(filtered)))
                assert cpu.get_ram().tobytes() == host.ram(), i
                assert np.array_equal(host.render(), rgb), i
                if done:
                    host = reset()


def test_pong_checkpoint_rebuilds_score_baseline_from_ram(pong):
    with retro.make_vec(pong, 1) as env:
        env.reset()
        initial = env.get_state()["scenario"]
        neutral = np.zeros((1, env.num_buttons), np.uint8)
        for _ in range(600):
            _, rewards, _, _, infos = env.step(neutral)
            if rewards[0]:
                break
        assert infos[0]["score1"] == 1
        state = env.get_state()
        expected_ram, expected_rewards, *_ = env.step(neutral)

        # Reusing the initial score cache would count the same point twice.
        saved = state["scenario"]
        scenario = dict(saved, values=initial["values"], previous=initial["previous"])
        env.set_state(dict(state, scenario=scenario))
        assert env.get_infos() == infos
        assert env.get_state()["scenario"] == saved
        ram, rewards, *_ = env.step(neutral)
        np.testing.assert_array_equal(ram, expected_ram)
        np.testing.assert_array_equal(rewards, expected_rewards)


def test_pong_checkpoint_fresh_process(pong):
    # Legacy Stella saves omit paddle repeat state. Restore a native save while
    # holding UP and compare the whole subsequent trajectory in a new process.
    action = np.zeros((1, 8), np.uint8)
    action[:, 4] = 1
    with retro.make_vec(pong, 1) as env:
        env.reset()
        empty = action * 0
        for _ in range(16):
            env.step(empty)
        for _ in range(7):
            env.step(action)
        state = env.get_state()
        actions = [action] * 9 + [empty] * 3 + [np.roll(action, 1, axis=1)] * 15
        digest = hashlib.sha256()
        digest.update(env.get_ram())
        digest.update(env.render())
        for buttons in actions:
            ram, reward, terminated, truncated, _ = env.step(buttons)
            for item in (ram, env.render(), reward, terminated, truncated):
                digest.update(item)
        child = """
import hashlib, pickle, sys
import stable_retro as retro
game, state, trace = pickle.load(sys.stdin.buffer)
with retro.make_vec(game, 1) as batch:
    batch.set_state(state)
    digest = hashlib.sha256()
    digest.update(batch.get_ram())
    digest.update(batch.render())
    for buttons in trace:
        ram, reward, terminated, truncated, _ = batch.step(buttons)
        for item in (ram, batch.render(), reward, terminated, truncated):
            digest.update(item)
    print(digest.hexdigest())
"""
        result = subprocess.run(
            [sys.executable, "-c", child],
            input=pickle.dumps((pong, state, actions)),
            capture_output=True,
            check=True,
        )
        assert result.stdout.decode().strip() == digest.hexdigest()
        before = env.get_state()
        bad = bytes([255]) * len(state["machine"]["data"])
        for machine in (
            dict(state["machine"], schema="unknown"),
            dict(state["machine"], data=bad, sha256=hashlib.sha256(bad).hexdigest()),
        ):
            with pytest.raises(ValueError):
                env.set_state(dict(state, machine=machine))
            assert env.get_state()["machine"] == before["machine"]


@pytest.mark.parametrize("restriction", [retro.Actions.FILTERED, retro.Actions.ALL])
def test_pong_all_input_masks(pong, restriction):
    with (
        retro.make(
            pong,
            state="Start",
            render_mode="rgb_array",
            use_restricted_actions=restriction,
        ) as cpu,
        retro.make_vec(pong, 1, use_restricted_actions=restriction) as gpu,
    ):
        cpu.reset()
        gpu.reset()
        for mask in np.random.default_rng(7).permutation(256):
            buttons = np.uint8((mask >> np.arange(8)) & 1)
            rgb, reward, done, truncated, info = cpu.step(buttons)
            ram, other_reward, other_done, other_truncated, other_info = gpu.step(
                buttons[None],
            )
            assert np.array_equal(gpu.render()[0], rgb), mask
            assert np.array_equal(ram[0], cpu.get_ram()), mask
            assert (
                other_reward[0],
                other_done[0],
                other_truncated[0],
                other_info[0],
            ) == (reward, done, truncated, info)
            if done or truncated:
                gpu.reset()
                cpu.reset()


def test_berzerk_rejects_pong_state(pong):
    reference_rom(BERZERK)
    with retro.make_vec(BERZERK, 1) as berzerk, retro.make_vec(pong, 1) as paddle:
        berzerk.reset()
        paddle.reset()
        checkpoint = paddle.get_state()
        before = berzerk.get_state()
        with pytest.raises(ValueError, match="mismatch"):
            berzerk.set_state(checkpoint)
        with pytest.raises(ValueError, match="checkpoint"):
            berzerk._native.restore_state(checkpoint["machine"])
        assert berzerk.get_state()["machine"] == before["machine"]


@pytest.mark.parametrize("limit", [17, 18, 19, 20, 30000])
def test_pong_frame_skip(pong, limit):
    pytest.importorskip("stable_baselines3")
    from scripts.benchmark_pong_ppo import pong_batch
    from scripts.evaluate_pong_ppo import wrap

    cpu = wrap(pong_batch("cpu", 2, 4, limit))
    gpu = wrap(pong_batch("cuda", 2, 4, limit))
    ends = []
    try:
        np.testing.assert_array_equal(cpu.reset(), gpu.reset())
        rng = np.random.default_rng(119)
        for i in range(2020 if limit == 30000 else 12):
            actions = [0, rng.integers(3)]
            expected = cpu.step(actions)
            actual = gpu.step(actions)
            for left, right in zip(expected[:3], actual[:3]):
                np.testing.assert_array_equal(left, right)
            for lane, (left, right) in enumerate(zip(expected[3], actual[3])):
                if expected[2][lane]:
                    ends.append(
                        (
                            i + 1,
                            lane,
                            right["raw_frames"],
                            right["TimeLimit.truncated"],
                        ),
                    )
                    np.testing.assert_array_equal(
                        left.pop("terminal_observation"),
                        right.pop("terminal_observation"),
                    )
                assert left == right
    finally:
        cpu.close()
        gpu.close()
    if limit == 30000:
        assert ends == [(764, 1, 3, False), (1711, 1, 3, False), (1964, 0, 3, False)]
    else:
        assert ends and all(e[2:] == ((limit - 1) % 4 + 1, True) for e in ends)


def test_cpu_frame_skip_pools_reused_rgb_buffer_at_boundary():
    gym = pytest.importorskip("gymnasium")
    pytest.importorskip("stable_baselines3")
    from stable_retro.gpu.atari_wrappers import AtariFrameSkip

    class Flicker(gym.Env):
        observation_space = gym.spaces.Box(0, 255, (1, 1, 3), dtype=np.uint8)
        action_space = gym.spaces.Discrete(1)

        def __init__(self):
            self.rgb = np.zeros((1, 1, 3), dtype=np.uint8)
            self.frames = 0

        def step(self, action):
            self.rgb[:] = 0
            self.rgb[..., self.frames] = 255
            self.frames += 1
            return self.rgb, 1.0, self.frames == 2, False, {}

    base = Flicker()
    for invalid in (False, 0, -1, 2.5):
        with pytest.raises(ValueError, match="positive integer"):
            AtariFrameSkip(base, invalid)
    pooled, reward, done, truncated, info = AtariFrameSkip(base, 4).step(0)
    np.testing.assert_array_equal(pooled, [[[255, 255, 0]]])
    assert (reward, done, truncated, info["raw_frames"]) == (2.0, True, False, 2)


@pytest.mark.parametrize("policy", ["full", "terminal", "none"])
def test_frame_skip_downloads_only_captured_lanes(pong, policy, monkeypatch):
    pytest.importorskip("stable_baselines3")
    from scripts.benchmark_pong_ppo import pong_batch

    env = pong_batch("cuda", 4, 4, 50, info_policy=policy)
    try:
        start = env.reset()
        env._elapsed[:] = [49, 48, 47, 0]
        obs_calls, info_calls = [], []
        observe, read = env.batch._observation, env.batch.get_infos

        def capture(indices=None, previous=None):
            images = observe(indices, previous)
            obs_calls.append((tuple(indices), len(images)))
            return images

        def values(indices=None):
            info_calls.append(tuple(indices))
            return read(indices)

        monkeypatch.setattr(env.batch, "_observation", capture)
        monkeypatch.setattr(env.batch, "get_infos", values)
        obs, _, dones, infos = env.step(np.zeros((4, 8), np.uint8))
        assert obs_calls == [((0,), 1), ((1,), 1), ((2,), 1), ((3,), 1), ((0, 1, 2), 3)]
        assert (
            info_calls
            == {
                "full": [(0,), (1,), (2,), (3,)],
                "terminal": [(0,), (1,), (2,)],
                "none": [],
            }[policy]
        )
        np.testing.assert_array_equal(dones, [True, True, True, False])
        np.testing.assert_array_equal(obs[:3], start[:3])
        assert [info["raw_frames"] for info in infos] == [1, 2, 3, 4]
        for lane, info in enumerate(infos):
            assert ("score1" in info) == (
                policy == "full" or (policy == "terminal" and lane < 3)
            )
            if lane < 3:
                assert info["TimeLimit.truncated"] and info[
                    "terminal_observation"
                ].shape == (84, 84, 1)
    finally:
        env.close()


def test_deferred_raster_matches_eager_at_early_boundaries(pong):
    pytest.importorskip("stable_baselines3")
    from stable_retro.gpu.atari_wrappers import AtariFrameSkipVecEnv

    envs = [
        AtariFrameSkipVecEnv(
            retro.make_vec(
                pong,
                4,
                obs_type=retro.Observations.IMAGE,
                image_format="gray84",
            ),
            frame_skip=4,
            max_episode_steps=400,
            info_policy="terminal",
            defer_raster=defer,
        )
        for defer in (False, True)
    ]
    try:
        np.testing.assert_array_equal(envs[0].reset(), envs[1].reset())
        rng = np.random.default_rng(42)
        for decision in range(20):
            if decision in (10, 13, 16):
                # Trigger the first boundary on frames one, two and three in
                # separate decisions. Another lane reaches the final frame.
                for env in envs:
                    env._elapsed[:] = [399 - (decision - 10) // 3, 0, 0, 396]
            actions = np.zeros((4, 8), dtype=np.uint8)
            directions = rng.integers(0, 3, 4)
            actions[:, 4] = directions == 1
            actions[:, 5] = directions == 2
            eager, deferred = (env.step(actions) for env in envs)
            if decision in (10, 13, 16):
                np.testing.assert_array_equal(deferred[2], [True, False, False, True])
                assert deferred[3][0]["raw_frames"] == 1 + (decision - 10) // 3
                assert deferred[3][3]["raw_frames"] == 4
            for expected, actual in zip(eager[:3], deferred[:3]):
                np.testing.assert_array_equal(expected, actual)
            for expected, actual in zip(eager[3], deferred[3]):
                assert expected.keys() == actual.keys()
                for key in expected:
                    np.testing.assert_equal(expected[key], actual[key])
    finally:
        for env in envs:
            env.close()


def test_stock_a2c_with_terminal_only_vecmonitor(pong):
    sb3 = pytest.importorskip("stable_baselines3")
    from stable_baselines3.common.vec_env import VecMonitor

    from stable_retro.gpu.sb3 import GpuVecEnv

    env = VecMonitor(
        GpuVecEnv(retro.make_vec(pong, 2), max_episode_steps=3, info_policy="terminal"),
        info_keywords=("score1",),
    )
    try:
        model = sb3.A2C("MlpPolicy", env, device="cpu", n_steps=4, seed=11)
        model.learn(total_timesteps=8)
        assert model.num_timesteps == 8 and all(
            "score1" in ep for ep in model.ep_info_buffer
        )
        assert len(model.ep_info_buffer) == 2
    finally:
        env.close()
