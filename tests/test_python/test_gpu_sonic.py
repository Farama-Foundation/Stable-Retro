"""Compare the Genesis CUDA Sonic profile against the libretro CPU core."""

import gzip
import hashlib
import os
import sys
from pathlib import Path

import numpy as np
import pytest

import stable_retro as retro
from stable_retro.gpu import capabilities
from stable_retro.gpu.genesis import REFERENCES

GAME = "SonicTheHedgehog-Genesis-v0"
GREEN_HILL = "GreenHillZone.Act1"
STATES = REFERENCES[GAME]["states"]


def test_sonic_profile_matches_bundled_states():
    assert set(STATES) == set(retro.data.list_states(GAME))
    for state, digest in STATES.items():
        path = Path(retro.data.get_file_path(GAME, state + ".state"))
        assert (
            hashlib.sha256(gzip.decompress(path.read_bytes())).hexdigest() == digest
        ), state


@pytest.fixture(scope="module")
def sonic_cuda():
    try:
        retro.data.get_romfile_path(GAME)
    except FileNotFoundError:
        if os.environ.get("STABLE_RETRO_REQUIRE_REFERENCE_ROMS") == "1":
            raise
        pytest.skip("Import the Sonic the Hedgehog Genesis reference ROM")
    capability = capabilities()["cuda"]["platforms"]["Genesis"]
    if not capability["available"]:
        if os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1":
            pytest.fail(capability["reason"])
        pytest.skip(capability["reason"])
    return GAME


def assert_frame(cpu, ram, rgb, frame):
    expected = cpu.get_ram()
    if sys.byteorder == "little":
        expected = expected.reshape(-1, 2)[:, ::-1].reshape(-1)
    np.testing.assert_array_equal(ram, expected, err_msg=f"RAM at frame {frame}")
    np.testing.assert_array_equal(
        rgb,
        cpu.em.get_screen(),
        err_msg=f"RGB at frame {frame}",
    )


@pytest.mark.parametrize(
    "state,trace,frames",
    [(state, "mixed", 300) for state in sorted(STATES)]
    + [
        (GREEN_HILL, "run-jump", 1800),
        (GREEN_HILL, "run", 1800),
        (GREEN_HILL, "random", 600),
        (GREEN_HILL, "clear", 2920),
    ],
)
def test_sonic_cpu_parity(sonic_cuda, state, trace, frames):
    rng = np.random.default_rng(119)
    with (
        retro.make(
            sonic_cuda,
            state=state,
            obs_type=retro.Observations.RAM,
            render_mode="rgb_array",
        ) as cpu,
        retro.make_vec(sonic_cuda, 2, state=state) as gpu,
    ):
        cpu.reset()
        gpu.reset()
        assert_frame(cpu, gpu.get_ram()[0], gpu.render()[0], 0)
        start, right, jump = (
            gpu.buttons.index(name) for name in ("START", "RIGHT", "B")
        )
        initial_act = cpu.data.lookup_all()["act"]
        cleared = scored = game_over = False
        for frame in range(frames):
            actions = rng.integers(0, 2, (2, gpu.num_buttons), dtype=np.uint8)
            actions[:, start] = 0
            if trace != "random" and (trace != "mixed" or frame % 128 < 96):
                actions[0] = 0
                actions[0, right] = 1
                if trace == "clear":
                    actions[0, jump] = frame % 45 < 24
                elif trace != "run":
                    actions[0, jump] = 12 < frame % 53 < 39
            checkpoint = gpu.get_state() if frame == frames // 2 else None
            _, reward, terminated, truncated, info = cpu.step(actions[0])
            actual = gpu.step(actions)
            ram, rewards, terminations, truncations, infos = actual
            rgb = gpu.render()
            assert_frame(cpu, ram[0], rgb[0], frame + 1)
            assert (reward, terminated, truncated, info) == (
                rewards[0],
                terminations[0],
                truncations[0],
                infos[0],
            ), f"scenario at frame {frame + 1}"
            if checkpoint is not None:
                gpu.set_state(checkpoint)
                replay = gpu.step(actions)
                for before, after in zip(actual[:4], replay[:4]):
                    np.testing.assert_array_equal(after, before)
                assert replay[4] == infos
                np.testing.assert_array_equal(gpu.render(), rgb)
            scored |= reward > 0
            cleared |= info["act"] != initial_act
            game_over |= terminated and info["lives"] == 0
            if terminated or truncated:
                cpu.reset()
                gpu.reset(mask=[1, 0])

        if trace == "clear":
            assert scored and cleared
        elif trace == "run":
            assert game_over
        elif trace == "run-jump":
            assert scored
        ram, rgb = gpu.get_ram(), gpu.render()
        gpu.reset(mask=[0, 1])
        np.testing.assert_array_equal(gpu.get_ram()[0], ram[0])
        np.testing.assert_array_equal(gpu.render()[0], rgb[0])
        cpu.reset()
        assert_frame(cpu, gpu.get_ram()[1], gpu.render()[1], 0)
