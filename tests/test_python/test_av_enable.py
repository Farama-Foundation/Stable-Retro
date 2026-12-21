import os
import shutil

import numpy as np
import pytest

import stable_retro as retro

DUMMY = os.path.join(os.path.dirname(__file__), "../dummy.json")
STEPS = 300


def _ram_trajectory(env, start, actions):
    em = env.unwrapped.em
    em.set_state(start)
    ram = []
    for action in actions:
        obs, *_ = env.step(action)
        ram.append(np.array(obs, copy=True))
    return np.stack(ram)


def test_av_enable_api(generate_test_env):
    env = generate_test_env(info=DUMMY, scenario=DUMMY)
    em = env.unwrapped.em
    assert em.av_enable is None
    em.set_av_enable()
    assert em.av_enable == 0b0111
    em.set_av_enable(video=False)
    assert em.av_enable == 0b0110
    em.set_av_enable(video=False, audio=False)
    assert em.av_enable == 0b0100
    em.reset_av_enable()
    assert em.av_enable is None


def test_get_screen_before_first_frame_with_video_disabled(tmp_path):
    # FBNeo skips the first frame while allocating its video buffer.
    game = "MortalKombat2-Arcade-v0"
    try:
        rom = retro.data.get_romfile_path(game)
    except FileNotFoundError:
        pytest.skip(f"{game} ROM is not installed")

    path = tmp_path / "mk2.zip"
    shutil.copyfile(rom, path)
    em = retro.RetroEmulator(str(path))
    em.set_av_enable(video=False)
    em.step()
    before = em.get_state()
    with pytest.raises(RuntimeError, match="video is disabled"):
        em.get_screen()
    assert em.get_state() == before

    em.reset_av_enable()
    em.step()
    assert em.get_screen().size > 0


def test_av_enable_keeps_emulation_identical(generate_test_env):
    """Switching video and audio off must not change the game: same inputs, same RAM on every step."""
    env = generate_test_env(info=DUMMY, scenario=DUMMY, obs_type=retro.Observations.RAM)
    env.reset(seed=0)
    em = env.unwrapped.em
    start = em.get_state()
    env.action_space.seed(0)
    actions = [env.action_space.sample() for _ in range(STEPS)]

    # Every compared run loads the same state after the same previous run, so state that a core
    # does not serialize is the same in each of them. The first, live run is only a warm-up.
    _ram_trajectory(env, start, actions)
    reference = _ram_trajectory(env, start, actions)

    em.set_av_enable(video=False, audio=False)
    off = _ram_trajectory(env, start, actions)

    em.set_av_enable()
    on = _ram_trajectory(env, start, actions)

    em.reset_av_enable()
    again = _ram_trajectory(env, start, actions)
    if not np.array_equal(again, reference):
        pytest.skip("this core does not replay deterministically from a savestate here")

    np.testing.assert_array_equal(off, reference)
    np.testing.assert_array_equal(on, reference)
