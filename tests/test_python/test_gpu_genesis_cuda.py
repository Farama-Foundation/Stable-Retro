"""Whole-machine Airstriker comparisons against the unchanged libretro core."""

import ctypes
import gzip
import importlib.util
import os
import pickle
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import stable_retro as retro


@pytest.fixture(scope="module")
def gpu():
    required = os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1"
    library = os.environ.get("STABLE_RETRO_GENESIS_TEST_LIBRARY")
    if library:
        spec = importlib.util.spec_from_file_location("_genesis_machine_cuda", library)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    else:
        module = (
            importlib.import_module("stable_retro._genesis_cuda")
            if required
            else pytest.importorskip("stable_retro._genesis_cuda")
        )
    if not hasattr(module, "Batch"):
        if required:
            pytest.fail("Build the whole-machine Genesis CUDA target")
        pytest.skip("The optional whole-machine Genesis CUDA target is not built")
    try:
        module.current_device()
    except RuntimeError as error:
        if required:
            pytest.fail(f"CUDA device unavailable: {error}")
        pytest.skip(f"CUDA device unavailable: {error}")
    return module


@pytest.fixture(scope="module")
def media():
    try:
        rom = Path(retro.data.get_file_path("Airstriker-Genesis-v0", "rom.md"))
        rom_bytes = rom.read_bytes()
    except FileNotFoundError:
        if os.environ.get("STABLE_RETRO_REQUIRE_REFERENCE_ROMS") == "1":
            pytest.fail("Import Airstriker for Genesis reference acceptance")
        pytest.skip("The locally supplied Airstriker reference ROM is unavailable")
    return rom_bytes, gzip.decompress((rom.parent / "Level1.state").read_bytes())


def canonical_ram(cpu):
    ram = cpu.get_ram()
    if sys.byteorder == "little":
        ram = ram.reshape(-1, 2)[:, ::-1].copy().reshape(-1)
    return ram


def actions(mode, count, seed=417):
    if mode == "random":
        rng = np.random.default_rng(seed)
        result = rng.integers(0, 2, (count, 12), dtype=np.uint8)
        result[:, 2:4] = 0
        result[:, 9:] = 0
        return result
    result = np.zeros((count, 12), np.uint8)
    if mode == "pulse":
        frames = np.arange(count)
        result[:, 0] = frames % 8 < 4
        result[:, 7] = frames % 240 < 120
        result[:, 6] = 1 - result[:, 7]
    return result


def masks(values):
    return np.sum(
        values.astype(np.uint16) << np.arange(12, dtype=np.uint16),
        axis=-1,
        dtype=np.uint16,
    )


def cpu_env():
    return retro.make(
        "Airstriker-Genesis-v0",
        state="Level1",
        render_mode="rgb_array",
        use_restricted_actions=retro.Actions.ALL,
    )


@pytest.mark.parametrize(
    "mode,count",
    [("pulse", 1800), ("noop", 1300), ("random", 600)],
)
def test_exact_frames_ram_scenario(gpu, media, mode, count):
    batch = gpu.Batch(1, *media)
    positive_reward = False
    terminated = False
    try:
        with cpu_env() as cpu:
            cpu.reset()
            batch.reset_envs(np.ones(1, np.uint8))
            np.testing.assert_array_equal(batch.ram()[0], canonical_ram(cpu))
            np.testing.assert_array_equal(batch.render()[0], cpu.em.get_screen())
            previous_score = 0
            trace = actions(mode, count)
            for frame, (action, mask) in enumerate(zip(trace, masks(trace))):
                _, reward, done, _, info = cpu.step(action)
                batch.step(np.asarray([mask], np.uint16))
                actual = batch.ram()[0]
                np.testing.assert_array_equal(
                    actual,
                    canonical_ram(cpu),
                    err_msg=f"RAM frame {frame}",
                )
                np.testing.assert_array_equal(
                    batch.render()[0],
                    cpu.em.get_screen(),
                    err_msg=f"pixels frame {frame}",
                )
                assert not batch.faults().any()
                score = int.from_bytes(actual[0x24E:0x252], "big")
                lives = int.from_bytes(actual[0x25A:0x25C], "big")
                gameover = int.from_bytes(actual[0x266:0x268], "big")
                assert (score, lives, gameover) == (
                    info["score"],
                    info["lives"],
                    info["gameover"],
                )
                assert reward == max(0, score - previous_score)
                assert done == (gameover == 1 and lives == 0)
                previous_score = score
                positive_reward |= reward > 0
                terminated |= done
        if mode == "pulse":
            assert positive_reward and terminated
        if mode == "noop":
            assert terminated
    finally:
        batch.close()


def test_independent_batch_and_masked_reset(gpu, media):
    count, frames = 33, 64
    traces = [
        actions(mode, frames, seed=i)
        for i, mode in enumerate(("noop", "pulse", "random"))
    ]
    expected = []
    with cpu_env() as cpu:
        for i, trace in enumerate(traces):
            cpu.reset()
            reference = []
            for frame, action in enumerate(trace):
                if frame == 31 and i == 1:
                    cpu.reset()
                cpu.step(action)
                reference.append((canonical_ram(cpu), cpu.em.get_screen().copy()))
            expected.append(reference)
    batch = gpu.Batch(count, *media)
    try:
        batch.reset_envs(np.ones(count, np.uint8))
        for frame in range(frames):
            if frame == 31:
                batch.reset_envs((np.arange(count) % 3 == 1).astype(np.uint8))
            batch.step(masks(np.asarray([traces[i % 3][frame] for i in range(count)])))
            ram, rgb = batch.ram(), batch.render()
            for i in range(count):
                np.testing.assert_array_equal(ram[i], expected[i % 3][frame][0])
                np.testing.assert_array_equal(rgb[i], expected[i % 3][frame][1])
            assert not batch.faults().any()
        batch.reset_envs(np.ones(count, np.uint8), advance=False)
        raw_ram = np.frombuffer(media[1], np.uint8, count=65536, offset=16)
        canonical = raw_ram.reshape(-1, 2)[:, ::-1].reshape(-1)
        np.testing.assert_array_equal(batch.ram(), np.tile(canonical, (count, 1)))
    finally:
        batch.close()


def test_named_checkpoint_cross_batch_replay_and_validation(gpu, media):
    first, second = gpu.Batch(2, *media), gpu.Batch(2, *media)
    try:
        first.reset_envs(np.ones(2, np.uint8))
        for mask in masks(actions("pulse", 70)):
            first.step(np.asarray([mask, 0], np.uint16))
        checkpoint = pickle.loads(pickle.dumps(first.capture_state(), protocol=5))
        initial_ram, initial_rgb = first.ram(), first.render()
        trace = masks(actions("random", 45))
        for mask in trace:
            first.step(np.asarray([mask, mask ^ 1], np.uint16))
        expected_ram, expected_rgb = first.ram(), first.render()
        second.validate_state(checkpoint)
        second.restore_state(checkpoint)
        np.testing.assert_array_equal(second.ram(), initial_ram)
        np.testing.assert_array_equal(second.render(), initial_rgb)
        recaptured = second.capture_state()
        for name in checkpoint["fields"]:
            np.testing.assert_array_equal(
                checkpoint["fields"][name],
                recaptured["fields"][name],
                err_msg=name,
            )
        for mask in trace:
            second.step(np.asarray([mask, mask ^ 1], np.uint16))
        np.testing.assert_array_equal(second.ram(), expected_ram)
        np.testing.assert_array_equal(second.render(), expected_rgb)
        program = """
import importlib.util, pickle, sys
name, library, media, state, trace = pickle.load(sys.stdin.buffer)
spec = importlib.util.spec_from_file_location(name, library)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
batch = module.Batch(2, *media)
batch.restore_state(state)
for action in trace:
    batch.step(action)
pickle.dump((batch.ram(), batch.render()), sys.stdout.buffer, protocol=5)
batch.close()
"""
        result = subprocess.run(
            [sys.executable, "-c", program],
            input=pickle.dumps(
                (
                    gpu.__name__,
                    gpu.__file__,
                    media,
                    checkpoint,
                    np.column_stack([trace, trace ^ 1]),
                ),
                protocol=5,
            ),
            capture_output=True,
            check=True,
            timeout=60,
        )
        restored_ram, restored_rgb = pickle.loads(result.stdout)
        np.testing.assert_array_equal(restored_ram, expected_ram)
        np.testing.assert_array_equal(restored_rgb, expected_rgb)
        malformed = pickle.loads(pickle.dumps(checkpoint, protocol=5))
        malformed["fields"]["sound_fm_ptr"].fill(255)
        with pytest.raises(ValueError, match="pointer/callback"):
            second.restore_state(malformed)
        np.testing.assert_array_equal(second.ram(), expected_ram)
        malformed["fields"]["work_ram"] = np.zeros((2, 1), np.uint8)
        with pytest.raises(ValueError, match="checkpoint array"):
            second.validate_state(malformed)
    finally:
        first.close()
        second.close()


def test_device_actions_outputs_and_retained_view_lifetime(gpu, media):
    driver = ctypes.CDLL("libcuda.so.1")
    driver.cuMemAlloc_v2.argtypes = [ctypes.POINTER(ctypes.c_uint64), ctypes.c_size_t]
    driver.cuMemcpyHtoD_v2.argtypes = [
        ctypes.c_uint64,
        ctypes.c_void_p,
        ctypes.c_size_t,
    ]
    driver.cuMemcpyDtoH_v2.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint64,
        ctypes.c_size_t,
    ]
    driver.cuMemFree_v2.argtypes = [ctypes.c_uint64]
    pointer = ctypes.c_uint64()
    batch = gpu.Batch(2, *media)
    try:
        batch.reset_envs(np.ones(2, np.uint8))
        state = batch.capture_state()
        action = np.asarray([129, 64], np.uint16)
        batch.step(action)
        expected = batch.ram()
        batch.restore_state(state)
        assert driver.cuMemAlloc_v2(ctypes.byref(pointer), action.nbytes) == 0
        assert driver.cuMemcpyHtoD_v2(pointer, action.ctypes.data, action.nbytes) == 0

        class CudaActions:
            __cuda_array_interface__ = {
                "shape": (2,),
                "strides": None,
                "typestr": "<u2",
                "data": (pointer.value, False),
                "version": 3,
            }

        batch.step_device(CudaActions())
        np.testing.assert_array_equal(batch.ram(), expected)
        view = batch.ram_device()
        image = batch.frames_device()
        expected_image = batch.render()
        batch.close()
        output = np.empty_like(expected)
        image_output = np.empty_like(expected_image)
        for source, destination in ((view, output), (image, image_output)):
            data = source.__cuda_array_interface__["data"][0]
            assert (
                driver.cuMemcpyDtoH_v2(
                    destination.ctypes.data,
                    data,
                    destination.nbytes,
                )
                == 0
            )
        np.testing.assert_array_equal(output, expected)
        np.testing.assert_array_equal(image_output, expected_image)
        with pytest.raises(RuntimeError, match="closed"):
            batch.step(action)
    finally:
        driver.cuMemFree_v2(pointer)
        batch.close()


def test_rejects_incompatible_media_and_action_shapes(gpu, media):
    with pytest.raises(ValueError, match="Unsupported Genesis ROM/state pair"):
        gpu.Batch(1, b"\0" + media[0][1:], media[1])
    batch = gpu.Batch(1, *media)
    try:
        with pytest.raises(ValueError, match="one uint16"):
            batch.step(np.zeros((1, 12), np.uint16))
        with pytest.raises(TypeError):
            batch.step(np.zeros(1, np.float32))
        with pytest.raises(ValueError, match="one uint8"):
            batch.reset_envs(np.ones(2, np.uint8))
    finally:
        batch.close()
