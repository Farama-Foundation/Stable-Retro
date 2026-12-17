import json
from pathlib import Path

import numpy as np
import pytest

import stable_retro as retro

DUMMY = str(Path(__file__).parents[1] / "dummy.json")


@pytest.mark.parametrize("obs_type", [retro.Observations.IMAGE, retro.Observations.RAM])
def test_frame_advance_matches_steps(generate_test_env, obs_type):
    env = generate_test_env(info=DUMMY, scenario=DUMMY, obs_type=obs_type)
    with pytest.raises(RuntimeError, match="reset"):
        env.advance_frames()
    env.reset()
    action = env.action_space.sample()
    for _ in range(120):
        env.step(action)
    state = env.em.get_state()
    for _ in range(5):
        expected, *_ = env.step(action)
    expected = expected.copy()
    expected_ram = env.get_ram()

    env.em.set_state(state)
    observed = env.advance_frames(np.int64(5), action)
    np.testing.assert_array_equal(observed, expected)
    np.testing.assert_array_equal(env.get_ram(), expected_ram)


@pytest.mark.parametrize("generate_test_env", ["Dekadence-Dekadrive"], indirect=True)
def test_frame_advance_scenario(generate_test_env, tmp_path):
    info_path = tmp_path / "data.json"
    info_path.write_text(
        json.dumps({"info": {"score": {"address": 0xFF7FFD, "type": "|u1"}}}),
    )
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(
        json.dumps(
            {
                "reward": {"variables": {"score": {"reward": 1}}},
                "done": {"script": "check_done"},
                "scripts": ["script.lua"],
            },
        ),
    )
    (tmp_path / "script.lua").write_text(
        "function check_done()\n"
        "    data.checked_frame = scenario.frame\n"
        "    return data.score == 17\n"
        "end\n",
    )
    env = generate_test_env(info=str(info_path), scenario=str(scenario_path))
    env.reset()
    env.advance_frames(120)
    action = np.zeros(env.action_space.shape, dtype=np.int8)
    env.data["score"] = 10
    env.step(action)
    frame = env.data["checked_frame"]
    total = env.data.total_reward()

    env.data["score"] = 17
    env.advance_frames(3)
    assert env.data["score"] == 17
    assert env.data["checked_frame"] == frame
    assert not env.data.is_done()
    assert env.data.total_reward() == total

    env.data["score"] = 19
    _, reward, _, _, info = env.step(action)
    assert info["checked_frame"] == frame + 1
    assert reward == 2
    assert env.data.total_reward() == total + reward


@pytest.mark.parametrize("generate_test_env", ["Dekadence-Dekadrive"], indirect=True)
@pytest.mark.parametrize("advance", [False, True])
def test_reset_discards_previous_episode_deltas(generate_test_env, tmp_path, advance):
    info = tmp_path / "data.json"
    info.write_text(
        json.dumps({"info": {"score": {"address": 0xFF7FFD, "type": "|u1"}}}),
    )
    scenario = tmp_path / "scenario.json"
    scenario.write_text(
        json.dumps(
            {
                "reward": {"variables": {"score": {"reward": 1, "penalty": 1}}},
                "done": {
                    "variables": {"score": {"measurement": "delta", "op": "negative"}},
                },
            },
        ),
    )
    env = generate_test_env(info=str(info), scenario=str(scenario))
    action = np.zeros(env.action_space.shape, dtype=np.int8)
    env.reset()
    env.advance_frames(120)
    env.data["score"] = 10
    env.initial_state = env.em.get_state()
    env.reset()
    env.data["score"] = 17
    if advance:
        env.advance_frames(3)
    else:
        env.step(action)

    env.reset()
    assert env.data["score"] == 10
    assert env.data.current_reward() == env.data.total_reward() == 0
    assert not env.data.is_done()
    env.data["score"] = 12
    assert env.step(action)[1] == 2


@pytest.mark.parametrize("generate_test_env", ["Dekadence-Dekadrive"], indirect=True)
def test_frame_advance_records_held_and_neutral_buttons(generate_test_env, tmp_path):
    env = generate_test_env(
        info=DUMMY,
        scenario=DUMMY,
        players=2,
        use_restricted_actions=retro.Actions.ALL,
    )
    env.reset()
    movie_path = str(tmp_path / "advance.bk2")
    env.initial_state = env.em.get_state()
    env.record_movie(movie_path)
    held = np.zeros(env.action_space.shape, dtype=np.int8)
    held[0] = held[env.num_buttons + 7] = 1
    env.step(held)
    env.advance_frames(2, held)
    env.advance_frames()
    env.stop_record()
    final_state = env.em.get_state()

    movie = retro.Movie(movie_path)
    env.em.set_state(movie.get_state())
    for expected in (held, held, held, np.zeros_like(held)):
        assert movie.step()
        buttons = [
            movie.get_key(i, p)
            for p in range(env.players)
            for i in range(env.num_buttons)
        ]
        np.testing.assert_array_equal(buttons, expected)
        env.step(buttons)
    assert not movie.step()
    assert env.em.get_state() == final_state
    movie.close()


@pytest.mark.parametrize("generate_test_env", ["Dekadence-Dekadrive"], indirect=True)
@pytest.mark.parametrize("writeable", [True, False])
def test_discrete_action_can_be_reused(generate_test_env, writeable):
    env = generate_test_env(
        info=DUMMY,
        scenario=DUMMY,
        players=2,
        use_restricted_actions=retro.Actions.DISCRETE,
    )
    env.reset()
    value = int(env.action_space.n) - 1
    action = np.array(value, dtype=np.int64)
    action.flags.writeable = writeable
    assert action in env.action_space

    env.advance_frames(2, action)
    assert action.item() == value
    env.step(action)
    assert action.item() == value
    np.testing.assert_array_equal(
        env.action_to_array(action), env.action_to_array(value),
    )


@pytest.mark.parametrize("generate_test_env", ["Dekadence-Dekadrive"], indirect=True)
def test_frame_advance_invalid_count(generate_test_env):
    env = generate_test_env(info=DUMMY, scenario=DUMMY)
    env.reset()
    state = env.em.get_state()
    for count in (0, -1, 1.5, True, np.bool_(True)):
        with pytest.raises(ValueError, match="positive integer"):
            env.advance_frames(count)
    assert env.em.get_state() == state
