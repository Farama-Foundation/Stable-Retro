import json
import os
import pickle
import subprocess
import sys
from importlib import import_module

import numpy as np
import pytest

import stable_retro as retro
from stable_retro.gpu import capabilities
from stable_retro.gpu.batch import DeviceArray
from stable_retro.gpu.scenario import ScenarioProgram


@pytest.fixture
def cuda():
    capability = capabilities()["cuda"]["platforms"]["Nes"]
    if not capability["available"]:
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1":
            pytest.fail(capability["reason"])
        pytest.skip(capability["reason"])
    native = import_module("stable_retro._nes_cuda")
    assert getattr(native, "core", None) == "FCEUmm", "Rebuild the FCEUmm CUDA target"
    return native


def controller_rom():
    # Original in-memory NROM diagnostic: continuously latch A into RAM[0]
    # and increment RAM[1]. No third-party ROM or save-state bytes.
    code = bytes(
        [
            0x78,
            0xA9,
            0x00,
            0x8D,
            0x00,
            0x20,
            0x8D,
            0x01,
            0x20,
            0xA9,
            0x01,
            0x8D,
            0x16,
            0x40,
            0xA9,
            0x00,
            0x8D,
            0x16,
            0x40,
            0xAD,
            0x16,
            0x40,
            0x85,
            0x00,
            0xE6,
            0x01,
            0x4C,
            0x09,
            0x80,
        ],
    )
    prg = bytearray([0xEA] * 16384)
    prg[: len(code)] = code
    prg[-6:] = bytes([0, 0x80] * 3)
    return b"NES\x1a\x01\x01" + bytes(10) + prg + bytes(8192)


def test_cuda_independence_rendering_and_scenario(cuda):
    with pytest.raises(TypeError):
        cuda.CudaBatch(4, 1)
    runtime = import_module("stable_retro._gpu_cuda")
    rendered = cuda.CudaBatch(4, 1, controller_rom())
    headless = cuda.CudaBatch(4, 1, controller_rom())
    assert rendered.name == headless.name == "cuda-console"
    program = ScenarioProgram(
        {"info": {"button": {"address": 0, "type": "|u1"}}},
        {
            "reward": {
                "variables": {
                    "button": {
                        "measurement": "absolute",
                        "op": "equal",
                        "reference": 0x41,
                        "reward": 3,
                    },
                },
            },
            "done": {"variables": {"button": {"op": "equal", "reference": 0x41}}},
        },
        ram_base=0,
        ram_size=2048,
    )
    scenario = runtime.ScenarioBatch(
        4,
        2048,
        program.variables,
        program.rewards,
        program.weights,
        program.done,
    )
    for _ in range(5):
        rendered.step(
            np.array([1, 0, 2, 128], np.uint8),
            render_frame=True,
            copy_obs=False,
        )
        headless.step(
            np.array([1, 0, 2, 128], np.uint8),
            render_frame=False,
            copy_obs=False,
        )
        np.testing.assert_array_equal(rendered.ram(), headless.ram())
        np.testing.assert_array_equal(rendered.ram()[:, 0], [0x41, 0x40, 0x40, 0x40])
        scenario.evaluate(rendered.ram_device())
        result = scenario.results()
        np.testing.assert_array_equal(result["values"], program.read(rendered.ram()))
        np.testing.assert_array_equal(result["rewards"], [3, 0, 0, 0])
        np.testing.assert_array_equal(result["dones"], [1, 0, 0, 0])
    assert not rendered.faults()


def test_cuda_instruction_budget_is_an_explicit_fault(cuda):
    batch = cuda.CudaBatch(1, 1, controller_rom())
    batch.set_instruction_budget(1)
    batch.step(np.zeros(1, np.uint8), render_frame=False, copy_obs=False)
    fault = batch.faults(clear=False)
    assert fault[0][1] == -1
    before = batch.ram()
    batch.step(np.zeros(1, np.uint8), render_frame=False, copy_obs=False)
    np.testing.assert_array_equal(batch.ram(), before)
    assert batch.faults(clear=False) == fault


def test_fceumm_apu_dma_and_irq_match_cpu(cuda, tmp_path):
    # Original NROM program: continuously restart IRQ-generating DMC samples.
    # RAM records IRQ/DMC counts and status; the main loop also exposes timing.
    code = bytearray(
        [
            0x78,
            0xD8,
            0xA2,
            0xFF,
            0x9A,
            0xA9,
            0,
            0x8D,
            0,
            0x20,
            0x8D,
            1,
            0x20,
            0x85,
            0,
            0x85,
            1,
            0x85,
            2,
            0x8D,
            0x17,
            0x40,
            0x8D,
            0x12,
            0x40,
            0x8D,
            0x13,
            0x40,
            0xA9,
            0x8F,
            0x8D,
            0x10,
            0x40,
            0xA9,
            0x10,
            0x8D,
            0x15,
            0x40,
            0x58,
        ],
    )
    loop = 0x8000 + len(code)
    code += bytes([0xE6, 3, 0x4C, loop & 255, loop >> 8])
    irq = bytes(
        [
            0x48,
            0xAD,
            0x15,
            0x40,
            0x85,
            2,
            0xE6,
            0,
            0x29,
            0x80,
            0xF0,
            7,
            0xE6,
            1,
            0xA9,
            0x10,
            0x8D,
            0x15,
            0x40,
            0x68,
            0x40,
        ],
    )
    rom = bytearray(controller_rom())
    rom[16 : 16 + len(code)] = code
    rom[16 + 0x100 : 16 + 0x100 + len(irq)] = irq
    rom[16 + 16384 - 6 : 16 + 16384] = bytes([0, 0x81, 0, 0x80, 0, 0x81])
    path = tmp_path / "dmc-irq.nes"
    path.write_bytes(rom)
    cpu = retro.RetroEmulator(str(path))
    # PowerNES does not reset every APU phase counter across CPU ROM loads.
    gpu = cuda.CudaBatch(2, 1, bytes(rom), cpu.get_state())
    try:
        counts = []
        for _ in range(60):
            cpu.step()
            gpu.step(np.zeros(2, np.uint8))
            state = cpu.get_state()
            ram = state.index(b"RAM\0") + 8
            expected = np.frombuffer(state[ram : ram + 2048], np.uint8)
            np.testing.assert_array_equal(gpu.ram(), np.tile(expected, (2, 1)))
            np.testing.assert_array_equal(gpu.render()[0, 8:-8, 8:-8], cpu.get_screen())
            assert not gpu.faults()
            counts.append(expected[:2].copy())
        assert np.ptp(np.array(counts), axis=0).min() > 0
    finally:
        del cpu


def test_fceumm_snapshot_validation_is_atomic(cuda):
    gpu = cuda.CudaBatch(33, 1, controller_rom())
    gpu.step(np.arange(33, dtype=np.uint8))
    state = gpu.capture_state()
    gpu.step(np.zeros(33, np.uint8))
    expected = gpu.ram()
    gpu.restore_state(state)
    gpu.step(np.zeros(33, np.uint8))
    np.testing.assert_array_equal(gpu.ram(), expected)
    pixels = gpu.render()
    mask = np.zeros(33, np.uint8)
    mask[[0, 32]] = 1
    gpu.reset_envs(mask)
    np.testing.assert_array_equal(gpu.ram()[1:32], expected[1:32])
    np.testing.assert_array_equal(gpu.render()[1:32], pixels[1:32])
    fresh = cuda.CudaBatch(2, 1, controller_rom())
    fresh.reset_envs(np.ones(2, np.uint8))
    np.testing.assert_array_equal(gpu.ram()[[0, 32]], fresh.ram())
    np.testing.assert_array_equal(gpu.render()[[0, 32]], fresh.render())
    before = gpu.capture_state()
    fields = {**before["fields"], "ARead": b"\xff" * len(before["fields"]["ARead"])}
    with pytest.raises(ValueError, match="snapshot"):
        gpu.restore_state({**before, "fields": fields})
    assert gpu.capture_state() == before
    different_rom = bytearray(controller_rom())
    different_rom[-1] = 1
    other = cuda.CudaBatch(33, 1, bytes(different_rom))
    with pytest.raises(ValueError, match="mismatch"):
        other.restore_state(state)


def test_fceumm_dlpack_retains_batch(cuda):
    import weakref

    torch = (
        import_module("torch")
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1"
        else pytest.importorskip("torch")
    )
    gpu = cuda.CudaBatch(2, 1, controller_rom())
    gpu.step(np.array([1, 0], np.uint8))
    expected = gpu.ram()
    owner = weakref.ref(gpu)
    tensor = torch.from_dlpack(gpu.ram_device())
    del gpu
    assert owner() is not None
    np.testing.assert_array_equal(tensor.cpu().numpy(), expected)


def test_fceumm_checkpoint_in_fresh_process(cuda, tmp_path):
    rom = controller_rom()
    gpu = cuda.CudaBatch(2, 1, rom)
    actions = np.array([1, 0], np.uint8)
    for _ in range(4):
        gpu.step(actions)
    state = gpu.capture_state()
    gpu.step(actions)
    path = tmp_path / "checkpoint.pkl"
    with path.open("wb") as stream:
        pickle.dump((rom, state, actions, gpu.ram(), gpu.render()), stream)
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import pickle, sys, numpy as np; "
            "from stable_retro import _nes_cuda as cuda; "
            "rom, state, actions, ram, rgb = pickle.load(open(sys.argv[1], 'rb')); "
            "gpu = cuda.CudaBatch(2, 1, rom); "
            "gpu.restore_state(state); gpu.step(actions); "
            "np.testing.assert_array_equal(gpu.ram(), ram); "
            "np.testing.assert_array_equal(gpu.render(), rgb); "
            "assert not gpu.faults()",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.fixture
def reference(cuda):
    try:
        retro.data.get_romfile_path("SuperMarioBros-Nes-v0")
    except FileNotFoundError:
        if os.environ.get("STABLE_RETRO_REQUIRE_REFERENCE_ROMS") == "1":
            pytest.fail(
                "Import the locally owned SuperMarioBros-Nes-v0 ROM for reference acceptance",
            )
        pytest.skip("Local Super Mario Bros. ROM is not imported")
    return "SuperMarioBros-Nes-v0"


def custom_scenario(tmp_path, types, scenario):
    data_path = tmp_path / "data.json"
    scenario_path = tmp_path / "scenario.json"
    data_path.write_text(
        json.dumps(
            {"info": {k: {"type": v, "address": 0x160} for k, v in types.items()}},
        ),
    )
    scenario_path.write_text(json.dumps(scenario))
    return {"info": str(data_path), "scenario": str(scenario_path)}


def test_decimal_rewards_done_and_snapshot_match_cpu(reference, tmp_path):
    config = custom_scenario(
        tmp_path,
        {"packed": "|d1", "digit": "|n1"},
        {
            "reward": {
                "variables": {
                    "digit": {"measurement": "absolute", "reward": 1},
                    "packed": {"reward": 1, "penalty": 1},
                },
            },
            "done": {"variables": {"packed": {"op": "equal", "reference": 55}}},
        },
    )
    with (
        retro.make(reference, render_mode="rgb_array", **config) as cpu,
        retro.make_vec(reference, 1, **config) as gpu,
    ):
        cpu.reset()
        gpu.reset()
        actions = np.zeros((1, cpu.num_buttons), dtype=np.uint8)
        for frame in range(2):
            _, reward, done, _, info = cpu.step(actions[0])
            _, rewards, dones, _, infos = gpu.step(actions)
            assert infos[0] == info == {"digit": 5, "packed": 55}
            assert (rewards[0], dones[0]) == (reward, done)
            assert done
            np.testing.assert_array_equal(gpu.program.read(gpu.get_ram()), [[5, 55]])
            if frame == 0:
                state = gpu.get_state()
                # Old snapshots stored 0xff as 15 and 165 in their delta baseline.
                old_values = np.array([15, 165], dtype=np.int64).tobytes()
                state["scenario"].update(values=old_values, previous=old_values)
                gpu.set_state(state)
                restored = gpu.get_state()["scenario"]
                assert restored["rewards"] == state["scenario"]["rewards"]
                assert restored["dones"] == state["scenario"]["dones"]
                assert (
                    restored["previous"]
                    == restored["values"]
                    == np.array([5, 55], dtype=np.int64).tobytes()
                )
            else:
                assert reward == 5


@pytest.mark.parametrize(
    "time,weights,op",
    [
        (1, {"credit": 2**25, "debit": -(2**25)}, "nonzero"),
        (0, {"a": 2**25, "b": -(2**25), "c": 1}, "nonzero"),
        (-25.5, {"product": 0.1}, ""),
    ],
    ids=["time-first", "variable-order", "rounded-product"],
)
def test_reward_accumulation_matches_cpu(reference, tmp_path, time, weights, op):
    config = custom_scenario(
        tmp_path,
        dict.fromkeys(weights, "|u1"),
        {
            "reward": {
                "time": {"reward": time},
                "variables": {
                    name: {"measurement": "absolute", "op": op, "reward": value}
                    for name, value in weights.items()
                },
            },
        },
    )
    with (
        retro.make(reference, render_mode="rgb_array", **config) as cpu,
        retro.make_vec(reference, 1, **config) as gpu,
    ):
        cpu.reset()
        gpu.reset()
        actions = np.zeros((1, cpu.num_buttons), dtype=np.uint8)
        _, reward, _, _, info = cpu.step(actions[0])
        assert set(info.values()) == {255}
        assert gpu.step(actions)[1][0] == reward


@pytest.mark.parametrize("trace", ["run-jump", "random", "noop"])
def test_nes_reference_accuracy(reference, trace):
    frames = int(os.environ.get("STABLE_RETRO_GPU_REFERENCE_FRAMES", "500"))
    rng = np.random.default_rng(7)
    cpu = retro.make(reference, render_mode="rgb_array")
    try:
        cpu.reset()
        with retro.make_vec(reference, 2) as gpu:
            gpu.reset()
            for frame in range(frames):
                np.testing.assert_array_equal(
                    gpu.get_ram()[0],
                    cpu.get_ram()[:2048],
                    err_msg=f"RAM at {frame}",
                )
                np.testing.assert_array_equal(
                    gpu.render()[0],
                    cpu.em.get_screen(),
                    err_msg=f"pixels at {frame}",
                )
                actions = np.zeros((2, cpu.num_buttons), dtype=np.uint8)
                if trace == "run-jump":
                    actions[0, [0, 7]] = 1
                    actions[0, 8] = frame % 50 >= 20
                elif trace == "random":
                    actions[0] = rng.integers(0, 2, cpu.num_buttons)
                _, reward, terminated, truncated, info = cpu.step(actions[0])
                _, rewards, terminations, truncations, infos = gpu.step(actions)
                assert (reward, terminated, truncated, info) == (
                    rewards[0],
                    terminations[0],
                    truncations[0],
                    infos[0],
                )
            before_ram, before_pixels = gpu.get_ram(), gpu.render()
            gpu.reset(mask=[0, 1])
            np.testing.assert_array_equal(gpu.get_ram()[0], before_ram[0])
            np.testing.assert_array_equal(gpu.render()[0], before_pixels[0])
            gpu.reset()
            cpu.reset()
            np.testing.assert_array_equal(gpu.get_ram()[0], cpu.get_ram()[:2048])
            np.testing.assert_array_equal(gpu.render()[0], cpu.em.get_screen())
    finally:
        cpu.close()


def test_snapshot_replay_and_device_actions(reference, cuda):
    masks = cuda.CudaBatch(1, 1, controller_rom())
    for address, value in enumerate([0x80, 0, 1, 0]):
        masks.poke_ram(address, value)
    raw = masks.ram_device()
    device_actions = DeviceArray(
        raw,
        raw.__cuda_array_interface__["data"][0],
        (2,),
        "<u2",
    )
    actions = np.zeros((2, 9), np.uint8)
    actions[0, 7] = actions[1, 0] = 1
    with retro.make_vec(reference, 2) as gpu:
        gpu.reset()
        state = gpu.get_state()
        expected = [gpu.step(actions) for _ in range(30)]
        final_pixels = gpu.render()
        gpu.set_state(state)
        for result in expected:
            views = gpu.step_device(device_actions)
            np.testing.assert_array_equal(gpu.get_ram(), result[0])
            scenario = gpu._scenario.results()
            np.testing.assert_array_equal(scenario["rewards"], result[1])
            np.testing.assert_array_equal(scenario["dones"], result[2])
            assert views["rewards"].__cuda_array_interface__["shape"] == (2,)
        np.testing.assert_array_equal(gpu.render(), final_pixels)
        before = gpu.get_state()
        invalid = {**state, "metadata": {**state["metadata"], "rom_sha1": "wrong"}}
        with pytest.raises(ValueError, match="mismatch"):
            gpu.set_state(invalid)
        invalid = {**state, "scenario": {**state["scenario"], "previous": b""}}
        with pytest.raises(ValueError, match="snapshot"):
            gpu.set_state(invalid)
        assert gpu.get_state() == before


@pytest.mark.parametrize(
    "obs_type,policy",
    [(retro.Observations.RAM, "MlpPolicy"), (retro.Observations.IMAGE, "CnnPolicy")],
)
def test_sb3_cuda_smoke(reference, obs_type, policy):
    if os.environ.get("STABLE_RETRO_REQUIRE_SB3") == "1":
        sb3 = import_module("stable_baselines3")
    else:
        sb3 = pytest.importorskip("stable_baselines3")
    from stable_retro.gpu.sb3 import GpuVecEnv

    env = GpuVecEnv(
        retro.make_vec(reference, 2, obs_type=obs_type),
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


@pytest.mark.parametrize("obs_type", [retro.Observations.RAM, retro.Observations.IMAGE])
def test_torch_device_views_keep_owners_alive(reference, obs_type):
    import weakref

    torch = (
        import_module("torch")
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1"
        else pytest.importorskip("torch")
    )
    gpu = retro.make_vec(reference, 2, obs_type=obs_type)
    gpu.reset()
    owner = weakref.ref(gpu._native)
    result = gpu.step_device(torch.zeros(2, dtype=torch.int64, device="cuda"))
    observations = torch.as_tensor(result["observations"], device="cuda")
    assert (
        observations.data_ptr()
        == result["observations"].__cuda_array_interface__["data"][0]
    )
    rewards = torch.as_tensor(result["rewards"], device="cuda")
    expected = gpu.get_ram() if obs_type == retro.Observations.RAM else gpu.render()
    del result
    gpu.close()
    assert owner() is not None
    np.testing.assert_array_equal(observations.cpu().numpy(), expected)
    assert rewards.shape == (2,)
    del observations
    assert owner() is None


@pytest.mark.parametrize("restricted", [retro.Actions.ALL, retro.Actions.FILTERED])
def test_nes_cached_host_action_table_matches_cpu(reference, restricted):
    with (
        retro.make(reference) as cpu,
        retro.make_vec(reference, 1, use_restricted_actions=restricted) as gpu,
    ):
        for mask in range(512):
            filtered = (
                cpu.data.filter_action(mask)
                if restricted == retro.Actions.FILTERED
                else mask
            )
            expected = (filtered & 0xFC) | ((filtered & 1) << 1) | ((filtered >> 8) & 1)
            actions = np.array(
                [[(mask >> button) & 1 for button in range(gpu.num_buttons)]],
                dtype=np.uint8,
            )
            assert gpu.encode_actions(actions)[0] == filtered
            assert gpu._encode_native_actions(actions)[0] == expected


@pytest.mark.parametrize("restricted", [retro.Actions.ALL, retro.Actions.FILTERED])
def test_nes_encoded_actions_round_trip(reference, restricted):
    torch = (
        import_module("torch")
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1"
        else pytest.importorskip("torch")
    )
    masks = np.arange(512, dtype=np.uint16)
    with retro.make_vec(
        reference,
        len(masks),
        use_restricted_actions=restricted,
    ) as gpu:
        actions = ((masks[:, None] >> np.arange(gpu.num_buttons)) & 1).astype(np.uint8)
        gpu.reset()
        expected = gpu.step(actions)[0]
        encoded = gpu.encode_actions(actions)
        assert encoded.dtype == np.uint16
        for source in (encoded, encoded.astype(np.int64), masks):
            gpu.reset()
            gpu.step_device(torch.as_tensor(source, device="cuda"))
            np.testing.assert_array_equal(gpu.get_ram(), expected)


def test_nes_action_repeat_uses_native_buttons(reference):
    if os.environ.get("STABLE_RETRO_REQUIRE_SB3") == "1":
        import_module("stable_baselines3")
    else:
        pytest.importorskip("stable_baselines3")
    from stable_retro.gpu.sb3 import ActionRepeatVecEnv

    with retro.make_vec(reference, 2) as gpu:
        actions = np.zeros((2, gpu.num_buttons), dtype=np.uint8)
        actions[0, gpu.buttons.index("A")] = 1
        actions[1, gpu.buttons.index("B")] = 1
        gpu.reset()
        gpu.step(actions)
        expected = gpu.step(actions)[0]
        env = ActionRepeatVecEnv(gpu, repeat=2)
        env.reset()
        np.testing.assert_array_equal(env.step(actions)[0], expected)
