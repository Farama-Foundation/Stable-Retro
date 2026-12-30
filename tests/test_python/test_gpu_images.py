import gc
import hashlib
import os
import pickle
from importlib import import_module

import numpy as np
import pytest

import stable_retro as retro
from stable_retro.gpu import capabilities
from stable_retro.gpu.atari2600 import Atari2600Batch
from stable_retro.gpu.batch import DeviceArray, NesBatch
from stable_retro.gpu.gameboy import GameBoyBatch
from stable_retro.gpu.genesis import GenesisBatch
from stable_retro.gpu.scenario import ScenarioProgram


@pytest.mark.parametrize(
    "cls,game",
    [
        (Atari2600Batch, "Pong-Atari2600-v0"),
        (GameBoyBatch, "BattleBull-GameBoy-v0"),
        (NesBatch, "SuperMarioBros-Nes-v0"),
        (GenesisBatch, "Airstriker-Genesis-v0"),
    ],
)
@pytest.mark.parametrize(
    "image_format,obs_type",
    [("gray84", retro.Observations.RAM), ("unknown", retro.Observations.IMAGE)],
)
def test_image_format_validation_precedes_rom_loading(
    cls,
    game,
    image_format,
    obs_type,
):
    with pytest.raises(ValueError, match="image_format"):
        cls(game, 1, image_format=image_format, obs_type=obs_type)


@pytest.fixture
def cuda_images():
    required = os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1"
    torch = import_module("torch") if required else pytest.importorskip("torch")
    cv2 = import_module("cv2") if required else pytest.importorskip("cv2")
    if not torch.cuda.is_available():
        if required:
            pytest.fail("A CUDA device is required")
        pytest.skip("No CUDA device")
    try:
        runtime = import_module("stable_retro._gpu_cuda")
    except ImportError:
        if required:
            raise
        pytest.skip("Build the optional CUDA runtime")
    return runtime, torch, cv2


def expected_gray(cv2, images):
    return np.stack(
        [
            cv2.resize(
                cv2.cvtColor(image, cv2.COLOR_RGB2GRAY),
                (84, 84),
                interpolation=cv2.INTER_AREA,
            )[..., None]
            for image in images
        ],
    )


@pytest.mark.parametrize(("height", "width"), [(210, 160), (224, 240), (224, 320)])
def test_grayscale_area_matches_opencv_and_owns_host_outputs(
    cuda_images,
    height,
    width,
):
    runtime, torch, cv2 = cuda_images
    rng = np.random.default_rng(42)
    images = rng.integers(0, 256, (3, height, width, 3), dtype=np.uint8)
    processor = runtime.ImageProcessor(3, height, width)
    with pytest.raises(RuntimeError, match="Process"):
        processor.download()
    tensor = torch.as_tensor(images, device="cuda")
    pointer = processor.process(tensor)
    actual = processor.download()
    np.testing.assert_array_equal(actual, expected_gray(cv2, images))
    view = DeviceArray(processor, pointer, actual.shape, "|u1")
    np.testing.assert_array_equal(
        torch.as_tensor(view, device="cuda").cpu().numpy(),
        actual,
    )
    saved = actual.copy()
    processor.process(torch.full_like(tensor, 255))
    np.testing.assert_array_equal(processor.download(), np.full_like(actual, 255))
    np.testing.assert_array_equal(actual, saved)


def test_grayscale_accepts_nes_overscan_and_producer_stream(cuda_images):
    runtime, torch, cv2 = cuda_images
    source = np.random.default_rng(7).integers(
        0,
        256,
        (2, 240, 256, 3),
        dtype=np.uint8,
    )
    tensor = torch.empty(source.shape, dtype=torch.uint8, device="cuda")
    stream = torch.cuda.Stream()
    with torch.cuda.stream(stream):
        tensor.copy_(torch.from_numpy(source), non_blocking=True)
    cropped = tensor[:, 8:-8, 8:-8]
    image = DeviceArray(
        tensor,
        cropped.data_ptr(),
        tuple(cropped.shape),
        "|u1",
        tuple(cropped.stride()),
    )
    image.__cuda_array_interface__["stream"] = stream.cuda_stream
    processor = runtime.ImageProcessor(2, 224, 240)
    processor.process(image)
    np.testing.assert_array_equal(
        processor.download(),
        expected_gray(cv2, source[:, 8:-8, 8:-8]),
    )
    image.__cuda_array_interface__["strides"] = (1, 1, 1, 1)
    with pytest.raises(ValueError, match="strides"):
        processor.process(image)
    with pytest.raises(ValueError, match="shape"):
        processor.process(tensor)


def test_legacy_torch_producer_stream_is_synchronized(cuda_images):
    runtime, torch, _ = cuda_images
    processor = runtime.ImageProcessor(1, 224, 320)
    image = torch.zeros((1, 224, 320, 3), dtype=torch.uint8, device="cuda")
    stream = torch.cuda.Stream()
    stream.wait_stream(torch.cuda.current_stream())
    with torch.cuda.stream(stream):
        torch.cuda._sleep(10_000_000)
        image.fill_(255)
    processor.process(image)
    np.testing.assert_array_equal(
        processor.download(),
        np.full((1, 84, 84, 1), 255, dtype=np.uint8),
    )
    encoder = runtime.ActionEncoder(1, np.arange(2, dtype=np.uint16))
    actions = torch.zeros(1, dtype=torch.int64, device="cuda")
    stream.wait_stream(torch.cuda.current_stream())
    with torch.cuda.stream(stream):
        torch.cuda._sleep(10_000_000)
        actions.fill_(1)
    view = DeviceArray(encoder, encoder.encode(actions), (1,), "<u2")
    assert torch.as_tensor(view, device="cuda").item() == 1


@pytest.mark.parametrize("typestr", ["<u2", "<i8"])
@pytest.mark.parametrize("encoder_kind", ["lookup", "nes"])
@pytest.mark.parametrize("invalid_pointer", ["misaligned", "host"])
def test_device_action_encoders_reject_invalid_pointers(
    cuda_images,
    typestr,
    encoder_kind,
    invalid_pointer,
):
    runtime, torch, _ = cuda_images
    if invalid_pointer == "misaligned":
        storage = torch.zeros(9, dtype=torch.uint8, device="cuda")
        pointer = storage.data_ptr() + 1
        error = "aligned"
    else:
        storage = np.zeros(1, dtype=typestr)
        pointer = storage.ctypes.data
        error = "CUDA device"
    actions = DeviceArray(storage, pointer, (1,), typestr)
    if encoder_kind == "lookup":
        encoder = runtime.ActionEncoder(1, np.arange(2, dtype=np.uint16))
        encode = encoder.encode
    else:
        program = ScenarioProgram(
            {"info": {"value": {"address": 0, "type": "|u1"}}},
            {},
            ram_base=0,
            ram_size=2048,
        )
        encoder = runtime.ScenarioBatch(
            1,
            2048,
            program.variables,
            program.rewards,
            program.weights,
            program.done,
        )

        def encode(values):
            encoder.encode_actions(values, False)

    with pytest.raises(ValueError, match=error):
        encode(actions)


@pytest.fixture(
    params=[
        "BattleBull-GameBoy-v0",
        "Airstriker-Genesis-v0",
        "MortalKombatII-Genesis-v0",
        "SonicTheHedgehog-Genesis-v0",
        "Pong-Atari2600-v0",
        "SuperMarioBros-Nes-v0",
    ],
)
def image_game(request, cuda_images):
    game = request.param
    system = game.split("-")[-2]
    if not capabilities()["cuda"]["platforms"][system]["available"]:
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1":
            pytest.fail(f"Build the {system} CUDA backend")
        pytest.skip(f"No {system} CUDA backend")
    try:
        retro.data.get_romfile_path(game)
    except FileNotFoundError:
        if os.environ.get("STABLE_RETRO_REQUIRE_REFERENCE_ROMS") == "1":
            raise
        pytest.skip(f"Import the {game} reference ROM")
    return game


@pytest.mark.parametrize("stream_metadata", ["absent", "none"])
def test_native_actions_wait_for_legacy_producer_stream(
    image_game,
    cuda_images,
    stream_metadata,
):
    _, torch, _ = cuda_images
    with retro.make_vec(image_game, 1) as batch:

        def machine_digest():
            return hashlib.sha256(
                pickle.dumps(batch._native.capture_state(), protocol=5),
            ).hexdigest()

        batch.reset()
        initial = batch.get_state()
        actions = np.zeros((1, batch.num_buttons), dtype=np.uint8)
        actions[0, batch.buttons.index("RIGHT")] = 1
        batch.step(actions)
        expected = machine_digest()
        batch.set_state(initial)
        batch.step(np.zeros_like(actions))
        assert machine_digest() != expected
        batch.set_state(initial)
        encoded = batch._encode_native_actions(actions)
        target = torch.as_tensor(encoded, device="cuda")
        pending = torch.zeros_like(target)
        view = DeviceArray(
            pending,
            pending.data_ptr(),
            (1,),
            "|u1" if batch.system == "Nes" else "<u2",
        )
        if stream_metadata == "absent":
            del view.__cuda_array_interface__["stream"]
            view.__cuda_array_interface__["version"] = 2
        else:
            view.__cuda_array_interface__["stream"] = None
        stream = torch.cuda.Stream()
        stream.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(stream):
            torch.cuda._sleep(50_000_000)
            pending.copy_(target)
        try:
            if batch.system == "Nes":
                batch._native.step_device(view, auto_reset=False, synchronize=True)
            else:
                batch._native.step_device(view)
        finally:
            stream.synchronize()
        assert machine_digest() == expected


def test_processed_batch_reset_replay_render_and_view_lifetime(image_game, cuda_images):
    _, torch, cv2 = cuda_images
    with (
        retro.make_vec(image_game, 3, obs_type=retro.Observations.IMAGE) as raw,
        retro.make_vec(
            image_game,
            3,
            obs_type=retro.Observations.IMAGE,
            image_format="gray84",
        ) as gray,
    ):
        rgb, _ = raw.reset()
        observed, _ = gray.reset()
        assert gray.single_observation_space.shape == (84, 84, 1)
        np.testing.assert_array_equal(observed, expected_gray(cv2, rgb))
        rng = np.random.default_rng(19)
        actions = rng.integers(0, 2, (3, raw.num_buttons), dtype=np.uint8)
        actions[
            :,
            raw.buttons.index("RESET" if raw.system == "Atari2600" else "START"),
        ] = 0
        for _ in range(5):
            expected = raw.step(actions)
            actual = gray.step(actions)
            np.testing.assert_array_equal(actual[0], expected_gray(cv2, expected[0]))
            for actual_field, expected_field in zip(actual[1:4], expected[1:4]):
                np.testing.assert_array_equal(actual_field, expected_field)
            assert actual[4] == expected[4]
        np.testing.assert_array_equal(gray.render(), raw.render())
        np.testing.assert_array_equal(
            gray.reset(mask=[0, 1, 0])[0],
            expected_gray(cv2, raw.reset(mask=[0, 1, 0])[0]),
        )
        snapshot = gray.get_state()
        expected = gray.step(actions)[0]
        gray.set_state(snapshot)
        np.testing.assert_array_equal(gray.step(actions)[0], expected)
        view = gray.observation_device()
        retained = torch.as_tensor(view, device="cuda")
        expected = retained.cpu().numpy().copy()
        gray.close()
        del view
        gc.collect()
        np.testing.assert_array_equal(retained.cpu().numpy(), expected)


@pytest.mark.parametrize("width", [1, 8, 32, 128])
def test_execution_geometry_does_not_change_frames(image_game, width):
    with (
        retro.make_vec(image_game, 3) as baseline,
        retro.make_vec(image_game, 3) as tuned,
    ):
        baseline._native.set_execution_width(32)
        tuned._native.set_execution_width(width)
        baseline.reset()
        tuned.reset()
        rng = np.random.default_rng(13)
        for _ in range(3):
            actions = rng.integers(0, 2, (3, baseline.num_buttons), dtype=np.uint8)
            a, b = baseline.step(actions), tuned.step(actions)
            for left, right in zip(a[:4], b[:4]):
                np.testing.assert_array_equal(left, right)
            assert a[4] == b[4]
            np.testing.assert_array_equal(baseline.render(), tuned.render())
        for invalid in (0, 3, 256):
            with pytest.raises(ValueError, match="power of two"):
                tuned._native.set_execution_width(invalid)


def test_gray84_sb3_frame_stacking_and_time_limit_update(image_game):
    sb3 = (
        import_module("stable_baselines3")
        if os.environ.get("STABLE_RETRO_REQUIRE_SB3") == "1"
        else pytest.importorskip("stable_baselines3")
    )
    from stable_baselines3.common.vec_env import VecFrameStack

    from stable_retro.gpu.sb3 import GpuVecEnv

    env = VecFrameStack(
        GpuVecEnv(
            retro.make_vec(
                image_game,
                2,
                obs_type=retro.Observations.IMAGE,
                image_format="gray84",
            ),
            max_episode_steps=3,
        ),
        n_stack=4,
    )
    try:
        model = sb3.PPO(
            "CnnPolicy",
            env,
            n_steps=4,
            batch_size=4,
            n_epochs=1,
            device="cuda",
            seed=29,
        )
        model.learn(total_timesteps=8)
        assert model.num_timesteps == 8
        assert model._n_updates == 1
    finally:
        env.close()


def test_split_step_results_and_dlpack_lifetimes(image_game, cuda_images):
    _, torch, cv2 = cuda_images
    with retro.make_vec(image_game, 3, obs_type=retro.Observations.IMAGE) as batch:
        batch.reset()
        actions = np.zeros((3, batch.num_buttons), np.uint8)
        actions[1, batch.buttons.index("RIGHT")] = 1
        _, rewards, dones, _, infos = batch.step(actions)
        result = batch._scenario.download_step_results()
        assert set(result) == {"rewards", "dones"}
        assert result["rewards"].base is result["dones"].base
        assert not np.shares_memory(result["rewards"], result["dones"])
        np.testing.assert_array_equal(result["rewards"], rewards)
        np.testing.assert_array_equal(result["dones"], dones)
        assert batch.get_infos([2, 0, 1]) == [infos[2], infos[0], infos[1]]
        assert batch.get_infos([2, 2, 0]) == [infos[2], infos[2], infos[0]]
        assert batch.get_infos([]) == []
        for invalid in ([-1], [3], [[1]], [0.5]):
            with pytest.raises(ValueError):
                batch.get_infos(invalid)
        bad_mask = np.array([1, 2, 0], np.uint8)
        with pytest.raises(ValueError, match="reset mask"):
            batch._native.reset_envs(bad_mask)
        views = batch.step_device(torch.zeros(3, dtype=torch.int64, device="cuda"))
        tensors = {name: torch.from_dlpack(view) for name, view in views.items()}
        expected = {
            name: torch.as_tensor(view, device="cuda").cpu().numpy()
            for name, view in views.items()
        }
        for name, tensor in tensors.items():
            assert tensor.data_ptr() == views[name].__cuda_array_interface__["data"][0]
        np.testing.assert_array_equal(expected["observations"], batch.render())
        np.testing.assert_array_equal(result["rewards"], rewards)
        np.testing.assert_array_equal(result["dones"], dones)
        del views
    for name, tensor in tensors.items():
        np.testing.assert_array_equal(tensor.cpu().numpy(), expected[name])


def test_selected_gray84_pooling_matches_opencv(cuda_images):
    runtime, torch, cv2 = cuda_images
    rng = np.random.default_rng(71)
    current, previous = rng.integers(0, 256, size=(2, 4, 210, 160, 3), dtype=np.uint8)
    images = torch.as_tensor(current, device="cuda")
    prior = torch.as_tensor(previous, device="cuda")
    proc = runtime.ImageProcessor(4, 210, 160)
    indices = np.array([3, 1], np.int64)
    proc.process(images, indices, prior)
    np.testing.assert_array_equal(
        proc.download(),
        expected_gray(cv2, np.maximum(current, previous)[indices]),
    )
    proc.process(images, np.array([], np.int64))
    assert proc.download().shape == (0, 84, 84, 1)
    with pytest.raises(ValueError, match="index"):
        proc.process(images, np.array([4], np.int64))
