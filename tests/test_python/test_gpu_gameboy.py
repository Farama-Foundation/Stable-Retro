import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pytest

import stable_retro as retro
from stable_retro.gpu.gameboy import GAME, GambatteHost

DIAGNOSTICS = (
    Path(__file__).resolve().parents[2] / "cores/gba/cinema/gb/mooneye-gb/acceptance"
)


@pytest.fixture(scope="module")
def native():
    from stable_retro.gpu import capabilities

    support = capabilities()["cuda"]["platforms"]["GameBoy"]
    if not support["available"]:
        if os.getenv("STABLE_RETRO_REQUIRE_CUDA") == "1":
            pytest.fail(support["reason"])
        pytest.skip(support["reason"])
    from stable_retro import _gb_cuda

    return _gb_cuda


@pytest.fixture(scope="module")
def cartridge():
    try:
        return Path(retro.data.get_romfile_path(GAME)).read_bytes()
    except FileNotFoundError:
        if os.getenv("STABLE_RETRO_REQUIRE_REFERENCE_ROMS") == "1":
            raise
        pytest.skip("Import the Battle Bull cartridge")


def digest(rgb, ram):
    result = hashlib.sha256(rgb)
    result.update(ram)
    return result.digest()


def test_native_host_preserves_checkpoint_base(monkeypatch):
    monkeypatch.setitem(sys.modules, "wasmtime", None)
    native = pytest.importorskip("stable_retro._gb_cuda")
    rom = (DIAGNOSTICS / "div_timing/test.gb").read_bytes()
    host = GambatteHost(native.host_module(), rom)
    host.step(0)
    base = host.image()
    # ROM-only batches used this exact arena as the base for v2 page deltas.
    assert hashlib.sha256(base).hexdigest() == (
        "af7fc9523ed56812e8ddafaffda8698352bf5710e0b2813ac95d32740f15ae61"
    )
    host.step(0)
    advanced = host.image()
    with pytest.raises(ValueError, match="arena"):
        host.set_image(b"")
    assert host.image() == advanced
    host.set_image(base)
    host.step(0)
    assert host.image() == advanced


def actions(seed, frames):
    result = np.zeros((frames, 9), dtype=np.uint8)
    if seed is not None:
        rng = np.random.default_rng(seed)
        for frame in range(0, frames, 12):
            chunk = result[frame : frame + 12]
            direction = rng.integers(5)
            if direction:
                chunk[:, 3 + direction] = 1
            chunk[:, 0] = rng.integers(2)
            chunk[:, 8] = rng.integers(2)
    return result


@pytest.mark.parametrize("mix_audio", [True, False])
def test_battlebull_traces(native, cartridge, mix_audio):
    traces = [actions(seed, 10000) for seed in (None, 119, 42)]
    expected = []
    for trace in traces:
        with retro.make(GAME, render_mode="rgb_array") as cpu:
            host = GambatteHost(native.host_module(), cartridge, cpu.initial_state)
            host.step(0)
            host.step(0)
            host.load_start()
            host.step(0)
            start = digest(cpu.reset()[0], cpu.get_ram())
            assert digest(host.render(), host.ram()) == start
            frames = []
            for index, action in enumerate(trace):
                rgb, reward, done, truncated, info = cpu.step(action)
                host.step(int(np.dot(action.astype("u2"), 1 << np.arange(9))))
                screen = digest(rgb, cpu.get_ram())
                assert digest(host.render(), host.ram()) == screen, index + 1
                assert not truncated
                reset = done or (trace is traces[0] and index == 1792)
                after = None
                if reset:
                    after = digest(cpu.reset()[0], cpu.get_ram())
                    host.load_start()
                    host.step(0)
                    assert digest(host.render(), host.ram()) == after
                frames.append((screen, reward, done, info, after))
            expected.append(frames)
    assert [i + 1 for i, row in enumerate(expected[1]) if row[2]] == [5651, 9807]
    assert [i + 1 for i, row in enumerate(expected[2]) if row[2]] == [4019, 8991]
    assert sum(row[1] for row in expected[1][:5651]) == 2500
    with retro.make_vec(GAME, 3, mix_audio=mix_audio) as batch:
        ram, _ = batch.reset()
        assert all(digest(img, data) == start for img, data in zip(batch.render(), ram))
        for frame, action in enumerate(zip(*traces)):
            ram, rewards, dones, truncated, info = batch.step(np.asarray(action))
            rgb = batch.render()
            assert not truncated.any()
            reset = []
            for i in range(3):
                screen, reward, done, values, after = expected[i][frame]
                assert digest(rgb[i], ram[i]) == screen, (frame + 1, i)
                assert (rewards[i], dones[i], info[i]) == (reward, done, values)
                reset.append(after is not None)
            if any(reset):
                ram, _ = batch.reset(mask=reset)
                rgb = batch.render()
                for i in range(3):
                    before, _, _, _, after = expected[i][frame]
                    assert digest(rgb[i], ram[i]) == (after or before), (frame + 1, i)


def test_mix_audio_can_toggle_across_reset_and_checkpoint(native, cartridge):
    with (
        retro.make_vec(GAME, 3) as eager,
        retro.make_vec(GAME, 3, mix_audio=False) as switched,
    ):
        eager.reset()
        switched.reset()
        assert eager.mix_audio and not switched.mix_audio
        for i, action in enumerate(actions(42, 80)):
            if i in (10, 30, 50):
                switched.mix_audio = not switched.mix_audio
                for batch in (eager, switched):
                    state = batch.get_state()
                    batch.step(np.tile(action, (3, 1)))
                    batch.set_state(state)
                    batch.reset(mask=[1, 0, 1])
            assert switched.mix_audio is (10 <= i < 30 or i >= 50)
            left = eager.step(np.tile(action, (3, 1)))
            right = switched.step(np.tile(action, (3, 1)))
            for expected, actual in zip(left, right):
                np.testing.assert_equal(expected, actual)
            np.testing.assert_array_equal(eager.render(), switched.render())


def test_reset_when_gambatte_repeats_previous_video(native, cartridge):
    with (
        retro.make(GAME, render_mode="rgb_array") as cpu,
        retro.make_vec(GAME, 1) as batch,
    ):
        host = GambatteHost(native.host_module(), cartridge, cpu.initial_state)
        host.step(0)
        host.step(0)
        host.load_start()
        host.step(0)
        start = cpu.reset()[0].copy()
        batch.reset()
        # With seed 42, the libretro call after frame 1,493 repeats the last image.
        trace = actions(42, 1494)
        for action in trace[:-1]:
            before = cpu.step(action)[0]
            host.step(int(np.dot(action.astype("u2"), 1 << np.arange(9))))
            batch.step(action[None])
        before = before.copy()
        assert not np.array_equal(before, start)
        after, _ = cpu.reset()
        np.testing.assert_array_equal(after, before)
        host.load_start()
        host.step(0)
        ram, _ = batch.reset()
        expected = digest(after, cpu.get_ram())
        assert digest(host.render(), host.ram()) == expected
        assert digest(batch.render()[0], ram[0]) == expected
        cpu_image, *_ = cpu.step(trace[-1])
        ram, *_ = batch.step(trace[-1][None])
        assert digest(batch.render()[0], ram[0]) == digest(cpu_image, cpu.get_ram())


@pytest.mark.parametrize(
    "name",
    ["div_timing", "timer/tim00", "oam_dma_start", "gpu/intr_2_mode0_timing"],
)
def test_rom_only_diagnostic(native, name):
    path = DIAGNOSTICS / name / "test.gb"
    rom = path.read_bytes()
    cpu = retro.RetroEmulator(str(path))
    data = retro.data.GameData()
    cpu.configure_data(data)
    batch = native.Batch(1, rom, b"")
    host = GambatteHost(native.host_module(), rom)
    host.step(0)
    for _ in range(180):
        cpu.step()
        host.step(0)
        batch.step(np.zeros(1, dtype="u2"))
        assert not batch.faults().any()
        ram = b"".join(
            bytes(data.memory.blocks[offset]) for offset in sorted(data.memory.blocks)
        )
        expected = digest(cpu.get_screen(), ram)
        assert digest(host.render(), host.ram()) == expected
        assert digest(batch.render()[0], batch.ram()[0]) == expected


@pytest.mark.parametrize("count", [1, 33, 257, 1024])
def test_lanes_reset_and_checkpoint(native, cartridge, count):
    with retro.make_vec(
        GAME,
        count,
        obs_type=retro.Observations.IMAGE,
        image_format="gray84",
    ) as batch:
        initial, _ = batch.reset()
        rng = np.random.default_rng(622)
        moves = rng.integers(2, size=(count, 9), dtype=np.uint8)
        for _ in range(3):
            batch.step(moves)
        before = batch.get_ram()
        mask = np.arange(count) % 3 == 0
        batch.reset(mask=mask)
        np.testing.assert_array_equal(batch.get_ram()[~mask], before[~mask])
        if count > 1:
            assert not np.array_equal(batch.get_ram()[0], batch.get_ram()[1])
        checkpoint = batch.get_state()
        expected = batch.step(moves)
        broken = dict(checkpoint, machine=dict(checkpoint["machine"]))
        arenas = checkpoint["machine"]["arenas"]
        broken["machine"]["arenas"] = (*arenas[:-1], arenas[-1][:-1])
        ram = batch.get_ram()
        with pytest.raises(ValueError, match="checkpoint page"):
            batch.set_state(broken)
        np.testing.assert_array_equal(batch.get_ram(), ram)
        broken["machine"]["arenas"] = arenas
        broken["machine"]["sha256"] = "0" * 64
        with pytest.raises(ValueError, match="checkpoint digest"):
            batch.set_state(broken)
        np.testing.assert_array_equal(batch.get_ram(), ram)
        batch.set_state(checkpoint)
        replay = batch.step(moves)
        for original, actual in zip(expected[:-1], replay[:-1]):
            np.testing.assert_array_equal(actual, original)
        assert expected[-1] == replay[-1]
        cv2 = pytest.importorskip("cv2")
        rgb = batch.render()
        for i in (0, count - 1):
            gray = cv2.resize(
                cv2.cvtColor(rgb[i], cv2.COLOR_RGB2GRAY),
                (84, 84),
                interpolation=cv2.INTER_AREA,
            )
            np.testing.assert_array_equal(replay[0][i, ..., 0], gray)
        assert initial.shape == (count, 84, 84, 1)


def test_checkpoint_depends_only_on_current_arenas(native, monkeypatch):
    from stable_retro.gpu import gameboy

    batch = native.Batch(3, mbc1_diagnostic(), b"")
    masks = np.array([1, 16, 256], np.uint16)
    batch.step(masks)
    batch.reset_envs(np.array([0, 1, 1], np.uint8))
    snapshot = batch.capture_state()
    assert snapshot["schema"] == "gambatte-arenas-v2"
    assert all(len(lane) <= 2**20 + 512 for lane in snapshot["arenas"])
    with pytest.raises(ValueError, match="base image"):
        batch.restore_state(dict(snapshot, initial_sha256="0" * 64))
    # Frozen lanes accumulate calls but retain exactly the same checkpoint.
    for _ in range(512):
        batch.step(masks, active=np.zeros(3, np.uint8))
    assert batch.capture_state() == snapshot

    # A v1 input/reset record restores once and is then captured as native state.
    inputs = np.array([[1, 16, 256], [513, 512, 512]], dtype="<u2").tobytes()
    legacy = dict(snapshot)
    del legacy["arenas"]
    del legacy["initial_sha256"]
    legacy.update(
        schema="gambatte-inputs-v1",
        inputs=inputs,
        sha256=hashlib.sha256(inputs).hexdigest(),
    )
    batch.step(masks)
    expected = (batch.ram(), batch.render())
    invalid = b"\xff\xff" + inputs[2:]
    with pytest.raises(ValueError, match="checkpoint action"):
        batch.restore_state(
            dict(legacy, inputs=invalid, sha256=hashlib.sha256(invalid).hexdigest()),
        )
    np.testing.assert_array_equal(batch.ram(), expected[0])
    batch.restore_state(legacy)
    batch.step(masks)
    np.testing.assert_array_equal(batch.ram(), expected[0])
    np.testing.assert_array_equal(batch.render(), expected[1])
    assert batch.capture_state()["schema"] == "gambatte-arenas-v2"

    def unexpected_replay(*args):
        pytest.fail("Native checkpoint attempted to replay input history")

    monkeypatch.setattr(gameboy, "restore_history", unexpected_replay)
    batch.restore_state(snapshot)
    batch.step(masks)
    np.testing.assert_array_equal(batch.ram(), expected[0])
    np.testing.assert_array_equal(batch.render(), expected[1])


def test_battlebull_device_view_and_fresh_process(native, cartridge, tmp_path):
    import pickle
    import subprocess

    torch = pytest.importorskip("torch")
    with retro.make_vec(GAME, 1) as batch:
        batch.reset()
        tensor = torch.tensor([1], dtype=torch.int64, device="cuda")
        view = batch.step_device(tensor)["observations"]
        expected = batch.get_ram()
        state = batch.get_state()
        files = tmp_path / "replay"
        files.write_bytes(pickle.dumps(state))
        checksum = hashlib.sha256(batch.step(np.ones((1, 9), np.uint8))[0]).hexdigest()
    assert torch.as_tensor(view, device="cuda").shape == expected.shape
    code = """
import hashlib, pickle, sys
from pathlib import Path
sys.modules["wasmtime"] = None
import numpy as np
import stable_retro as retro
with retro.make_vec(sys.argv[2], 1) as env:
    env.set_state(pickle.loads(Path(sys.argv[1]).read_bytes()))
    assert hashlib.sha256(env.step(np.ones((1,9),np.uint8))[0]).hexdigest() == sys.argv[3]
"""
    subprocess.run([sys.executable, "-c", code, str(files), GAME, checksum], check=True)


def test_scenario_unmapped_addresses():
    from stable_retro.gpu.gameboy import BLOCKS
    from stable_retro.gpu.scenario import ScenarioProgram

    def compile_address(address, dtype):
        return ScenarioProgram(
            {"info": {"v": {"address": address, "type": dtype}}},
            {},
            ram_base=0x8000,
            ram_size=24864,
            ram_blocks=BLOCKS,
        )

    assert compile_address(0xFF80, "|u1").variables[0, 0] == 24736
    with pytest.raises(ValueError, match="RAM region"):
        compile_address(0xE000, "|u1")
    with pytest.raises(ValueError, match="RAM region"):
        compile_address(0xFE9F, "<u2")


def mbc1_diagnostic():
    # Original SM83 test program. It reads a marker in switchable ROM bank 2,
    # stores joypad bits in battery RAM bank 1, then mirrors them into bank 0.
    rom = bytearray(65536)
    rom[0x100:0x103] = bytes.fromhex("c3 50 01")  # jp $0150
    rom[0x147:0x14A] = bytes([3, 1, 3])  # MBC1 + battery, 64 KiB ROM, 32 KiB RAM
    rom[2 * 0x4000] = 0x6B
    setup = bytes.fromhex(
        "f3 3e 02 ea 00 20 fa 00 40 ea 00 c0 3e 0a ea 00 00 3e 01 ea 00 60 3e 10 e0 00",
    )
    # Count boots in battery bank 0. Starting from 0xff makes the first increment zero.
    setup += bytes.fromhex("af ea 00 40 fa 01 a0 3c ea 01 a0")
    loop = bytes.fromhex(
        "3e 01 ea 00 40 f0 00 2f e6 0f ea 00 a0 fa 00 a0 47 af ea 00 40 78 ea 00 a0 ea 01 c0",
    )
    address = 0x150 + len(setup)
    code = setup + loop + b"\xc3" + address.to_bytes(2, "little")
    rom[0x150 : 0x150 + len(code)] = code
    rom[0x14D] = (-sum(rom[0x134:0x14D]) - 25) & 0xFF
    return bytes(rom)


def test_mbc1_battery_banking(native, tmp_path):
    rom = mbc1_diagnostic()
    path = tmp_path / "mbc1.gb"
    path.write_bytes(rom)
    cpu = retro.RetroEmulator(str(path))
    data = retro.data.GameData()
    cpu.configure_data(data)
    batch = native.Batch(2, rom, b"")
    masks = np.array([256, 1], dtype=np.uint16)
    cpu.set_button_mask(np.array([0, 0, 0, 0, 0, 0, 0, 0, 1], np.uint8), 0)
    for _ in range(4):
        cpu.step()
        batch.step(masks)
        assert not batch.faults().any()
        ram = batch.ram()
        assert ram[0].tobytes() == b"".join(
            bytes(data.memory.blocks[o]) for o in sorted(data.memory.blocks)
        )
        assert ram[:, 0x4000].tolist() == [0x6B, 0x6B]
        assert ram[:, 0x2000].tolist() == [1, 2]
        assert ram[:, 0x4001].tolist() == [1, 2]
    batch.reset_envs(np.array([1, 0], np.uint8))
    assert batch.ram()[:, 0x2001].tolist() == [1, 0]
    state = batch.capture_state()
    batch.step(masks[::-1].copy())
    expected = batch.ram()
    batch.restore_state(state)
    batch.step(masks[::-1].copy())
    np.testing.assert_array_equal(batch.ram(), expected)


def test_battlebull_repeat_matches_cpu_on_early_terminal(native, cartridge):
    from scripts.benchmark_battlebull_ppo import BattleBullVecEnv, cpu_game

    cpu = cpu_game(12)
    gpu = BattleBullVecEnv(2, 12)
    try:
        start, _ = cpu.reset()
        observed = gpu.reset()
        np.testing.assert_array_equal(start, observed[0])
        cpu.env.env._max_episode_steps = 5
        gpu.max_episode_steps = 100
        gpu._elapsed[0] = 95
        control = np.array([2, 1, 0])
        last, total, _, truncated, info = cpu.step(control)
        observed, reward, dones, infos = gpu.step(np.tile(control, (2, 1)))
        assert truncated and dones.tolist() == [True, False]
        assert reward[0] == total
        assert infos[0]["raw_frames"] == info["raw_frames"] == 5
        assert infos[1]["raw_frames"] == 12
        np.testing.assert_array_equal(infos[0]["terminal_observation"], last)
        np.testing.assert_array_equal(observed[0], cpu.reset()[0])
    finally:
        gpu.close()
        cpu.close()


@pytest.mark.parametrize("policy", ["full", "terminal", "none"])
def test_repeat_stops_at_first_boundary(native, cartridge, tmp_path, policy):
    from stable_retro.gpu.gameboy import BLOCKS
    from stable_retro.gpu.sb3 import ActionRepeatVecEnv

    # This game counter reaches 52 on the third frame after the qualified start.
    variables = {
        f"bank{i}": {"address": base, "type": ">u2"}
        for i, (base, _) in enumerate(BLOCKS)
    }
    variables["timer"] = {"address": 0xC14E, "type": "|u1"}
    info = tmp_path / "data.json"
    info.write_text(json.dumps({"info": variables}))
    scenario = tmp_path / "scenario.json"
    scenario.write_text(
        json.dumps(
            {
                "done": {"variables": {"timer": {"op": "equal", "reference": 52}}},
                "reward": {"variables": {"timer": {"reward": 0.25}}},
            },
        ),
    )
    options = dict(
        info=str(info),
        scenario=str(scenario),
        obs_type=retro.Observations.RAM,
    )
    action = np.zeros(9, np.uint8)
    with retro.make(GAME, render_mode="rgb_array", **options) as cpu:
        cpu.reset()
        samples = [cpu.step(action) for _ in range(3)]
    assert [row[2] for row in samples] == [False, False, True]

    with retro.make_vec(GAME, 3, **options) as batch:
        env = ActionRepeatVecEnv(batch, 8, max_episode_steps=8, info_policy=policy)
        env.reset()
        env._elapsed[:] = [7, 5, 0]
        _, rewards, dones, infos = env.step(np.tile(action, (3, 1)))
        assert dones.all() and env._elapsed.tolist() == [0, 0, 0]
        for lane, frames in enumerate([1, 3, 3]):
            observation, _, terminated, _, values = samples[frames - 1]
            assert rewards[lane] == sum(row[1] for row in samples[:frames])
            assert infos[lane].pop("raw_frames") == frames
            assert infos[lane].pop("TimeLimit.truncated") == (not terminated)
            np.testing.assert_array_equal(
                infos[lane].pop("terminal_observation"),
                observation,
            )
            assert infos[lane] == ({} if policy == "none" else values)


@pytest.mark.parametrize(
    "name",
    [
        "div_timing",
        "oam_dma_start",
        pytest.param(
            "timer/tim00",
            marks=pytest.mark.xfail(
                strict=True,
                reason="Pinned Gambatte reports D=05, Mooneye expects 04",
            ),
        ),
        pytest.param(
            "gpu/intr_2_mode0_timing",
            marks=pytest.mark.xfail(
                strict=True,
                reason="Pinned Gambatte reports D=02, Mooneye expects 01",
            ),
        ),
    ],
)
def test_mooneye_hardware_result(name):
    # The vendored Mooneye ROM leaves Fibonacci values in BC, DE, HL on success.
    cpu = retro.RetroEmulator(str(DIAGNOSTICS / name / "test.gb"))
    for _ in range(180):
        cpu.step()
    state = cpu.get_state()
    del cpu
    fields = {}
    offset = 5 + int.from_bytes(state[2:5], "big")
    while offset < len(state):
        end = state.index(0, offset)
        size = int.from_bytes(state[end + 1 : end + 4], "big")
        fields[state[offset:end]] = state[end + 4 : end + 4 + size]
        offset = end + 4 + size
    registers = [int.from_bytes(fields[bytes([key])], "big") for key in b"bcdehl"]
    assert registers == [3, 5, 8, 13, 21, 34]


def test_reject_unqualified_state_and_cgb(native, cartridge):
    with pytest.raises(ValueError, match="Unqualified"):
        native.Batch(1, cartridge, bytes(26678))
    cgb = Path(__file__).resolve().parents[1] / "roms/dox-fire.gb"
    assert cgb.read_bytes()[0x143] & 0x80
    with pytest.raises(ValueError, match="Unsupported DMG"):
        native.Batch(1, cgb.read_bytes(), b"")
