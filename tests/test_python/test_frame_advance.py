import csv
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

import stable_retro as retro
from stable_retro.scripts.playback_movie import load_movie, playback_movie

DUMMY = str(Path(__file__).parents[1] / "dummy.json")


@pytest.fixture
def score_info(tmp_path):
    # An unused RAM byte after the Dekadrive intro has initialized.
    info = tmp_path / "data.json"
    info.write_text(
        json.dumps({"info": {"score": {"address": 0xFF7FFD, "type": "|u1"}}}),
    )
    return str(info)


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
def test_frame_advance_scenario(generate_test_env, tmp_path, score_info):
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
    env = generate_test_env(info=score_info, scenario=str(scenario_path))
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
def test_reset_discards_previous_episode_deltas(
    generate_test_env,
    tmp_path,
    score_info,
    advance,
):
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
    env = generate_test_env(info=score_info, scenario=str(scenario))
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
    for frame, expected in enumerate((held, held, held, np.zeros_like(held))):
        assert movie.step()
        assert movie.is_frame_advance == (frame > 0)
        buttons = [
            movie.get_key(i, p)
            for p in range(env.players)
            for i in range(env.num_buttons)
        ]
        np.testing.assert_array_equal(buttons, expected)
        if movie.is_frame_advance:
            env.advance_frames(action=buttons)
        else:
            env.step(buttons)
    assert not movie.step()
    assert env.em.get_state() == final_state
    movie.close()


@pytest.mark.parametrize("generate_test_env", ["Dekadence-Dekadrive"], indirect=True)
@pytest.mark.parametrize("players", [1, 2])
def test_movie_replays_scenario_pauses(
    generate_test_env,
    tmp_path,
    score_info,
    players,
):
    scenario = tmp_path / "scenario.json"
    scenario.write_text(
        json.dumps(
            {
                "rewards": [{"time": {"reward": 1}}, {"time": {"reward": -2}}],
                "done": {"script": "check_done"},
                "scripts": ["script.lua"],
            },
        ),
    )
    (tmp_path / "script.lua").write_text(
        "function check_done()\n"
        "    data.score = data.score + 1\n"
        "    data.checked_frame = scenario.frame\n"
        "    return data.score == 4\n"
        "end\n",
    )
    env = generate_test_env(
        info=score_info,
        scenario=str(scenario),
        players=players,
        use_restricted_actions=retro.Actions.ALL,
    )
    env.reset()
    env.advance_frames(120)
    env.data["score"] = 0
    env.initial_state = env.em.get_state()
    path = str(tmp_path / "paused.bk2")
    env.record_movie(path)
    env.reset()
    action = np.zeros(env.action_space.shape, dtype=np.int8)
    env.step(action)
    env.advance_frames(3)
    env.step(action)
    env.advance_frames()
    env.stop_record()
    final = env.em.get_state()
    totals = [env.data.total_reward(p) for p in range(players)]

    movie = retro.Movie(path)
    assert movie.step()  # reset frame
    env.initial_state = movie.get_state()
    env.reset()
    monitor = Mock()
    actions = tmp_path / "actions.npz"
    playback_movie(env, movie, monitor_csv=monitor, npy_file=actions)
    movie.close()
    assert env.em.get_state() == final
    assert env.data["checked_frame"] == 2
    assert [env.data.total_reward(p) for p in range(players)] == totals
    rewards = {"r": 2} if players == 1 else {"r0": 2, "r1": -4}
    monitor.writerow.assert_called_once_with({**rewards, "l": 2, "t": 6 / 60})
    with np.load(actions) as replay:
        assert len(replay["actions"]) == 6
        np.testing.assert_array_equal(replay["frame_advance"], [0, 1, 1, 1, 0, 1])


@pytest.mark.parametrize("start", ["reset", "after_reset", "midgame"])
@pytest.mark.parametrize("advance", [False, True])
def test_load_movie_preserves_first_input(tmp_path, start, advance):
    path = str(tmp_path / "held.bk2")
    with retro.make("Airstriker-Genesis-v0", render_mode="rgb_array") as env:
        held = np.zeros(env.action_space.shape, dtype=np.int8)
        held[env.buttons.index("RIGHT")] = 1
        if start == "reset":
            env.record_movie(path)
        env.reset()
        if start == "midgame":
            env.advance_frames(12)
        if start != "reset":
            env.record_movie(path)
        if advance:
            env.advance_frames(action=held)
        else:
            env.step(held)
        env.stop_record()
        expected = env.em.get_state()

    env, movie, duration = load_movie(path)
    archive = tmp_path / "inputs.npz"
    try:
        assert movie.starts_with_reset == (start == "reset")
        assert duration == 1
        playback_movie(env, movie, npy_file=archive)
        assert env.em.get_state() == expected
        with np.load(archive) as inputs:
            np.testing.assert_array_equal(inputs["actions"], [held])
            np.testing.assert_array_equal(inputs["frame_advance"], [advance])
    finally:
        movie.close()
        env.close()


def test_ending_padding_ignores_episode_boundaries(tmp_path, monkeypatch):
    # Repeated done transitions used to reset the padding counter forever.
    scenario = tmp_path / "scenario.json"
    scenario.write_text(
        json.dumps(
            {
                "reward": {"time": {"reward": 1}},
                "done": {"script": "done"},
                "scripts": ["script.lua"],
            },
        ),
    )
    (tmp_path / "script.lua").write_text(
        "function done() return scenario.frame % 2 == 0 end\n",
    )
    path = str(tmp_path / "ending.bk2")
    with retro.make(
        "Airstriker-Genesis-v0",
        scenario=str(scenario),
        render_mode="rgb_array",
    ) as env:
        env.record_movie(path)
        env.reset()
        neutral = np.zeros(env.action_space.shape, dtype=np.int8)
        env.step(neutral)
        env.advance_frames(3)
        env.step(neutral)
        env.advance_frames(2)
        env.stop_record()

        movie = retro.Movie(path)
        assert movie.step()  # reset
        env.reset()
        original_step = env._step_emulator
        frames = 0

        def bounded_step(*args, **kwargs):
            nonlocal frames
            frames += 1
            assert frames <= 9
            return original_step(*args, **kwargs)

        monkeypatch.setattr(env, "_step_emulator", bounded_step)
        monitor = Mock()
        archive = tmp_path / "inputs.npz"
        playback_movie(
            env,
            movie,
            monitor_csv=monitor,
            npy_file=archive,
            info_file=True,
            video_delay=-(7 + 2),  # --ending 2
        )
        movie.close()
        assert frames == 9
        assert env.data.is_done()
        assert env.data.total_reward() == 3  # reset and two steps
        monitor.writerow.assert_called_once_with({"r": 2, "l": 2, "t": 5 / 60})
        with np.load(archive, allow_pickle=True) as inputs:
            assert len(inputs["actions"]) == len(inputs["info"]) == 7
            np.testing.assert_array_equal(
                inputs["frame_advance"],
                [0, 1, 1, 1, 0, 1, 1],
            )


def test_playback_cli_counts_only_scenario_steps(tmp_path):
    with retro.make(
        "Airstriker-Genesis-v0",
        record=str(tmp_path),
        render_mode="rgb_array",
    ) as env:
        env.reset()
        action = np.zeros(env.action_space.shape, dtype=np.int8)
        env.step(action)
        env.advance_frames(3)
        env.step(action)
        env.stop_record()

    report = tmp_path / "report.csv"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "stable_retro.scripts.playback_movie",
            "--no-video",
            "--csv-out",
            str(report),
            str(next(tmp_path.glob("*.bk2"))),
        ],
        check=True,
        timeout=30,
    )
    with report.open() as f:
        next(f)  # Monitor metadata
        (row,) = csv.DictReader(f)
    assert int(row["l"]) == 2
    assert float(row["t"]) == pytest.approx(5 / 60)


def test_playback_cli_finds_experimental_games_in_spawned_workers(tmp_path):
    game = "Airstriker-Genesis-v0"
    with retro.make(game, record=str(tmp_path), render_mode="rgb_array") as env:
        env.reset()
        env.step(np.zeros(env.action_space.shape, dtype=np.int8))
        env.stop_record()

    # During playback the game is available only as an experimental integration.
    shutil.copytree(
        Path(retro.data.path()) / "stable" / game,
        tmp_path / "experimental" / game,
    )
    movie = next(tmp_path.glob("*.bk2"))
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import multiprocessing, sys\n"
            "from stable_retro.scripts.playback_movie import main\n"
            "multiprocessing.set_start_method('spawn')\n"
            "main(sys.argv[1:])",
            "--no-video",
            "--npy-actions",
            str(movie),
        ],
        env={**os.environ, "RETRO_DATA_PATH": str(tmp_path)},
        check=True,
        timeout=60,
    )
    with np.load(movie.with_suffix(".npz")) as replay:
        assert len(replay["actions"]) == 1


@pytest.mark.parametrize("markers", [b"", b"\x00", b"\x00\x02", b"\x00\x01\x00"])
def test_movie_rejects_corrupt_frame_advance_metadata(tmp_path, markers):
    path = tmp_path / "corrupt.bk2"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Header.txt", "Platform GEN\nGameName homebrew\n")
        archive.writestr("Core.bin", b"")
        archive.writestr(
            "Input Log.txt",
            "[Input]\nLogKey:#P1 B|\n|..|.|\n|..|B|\n[/Input]",
        )
        archive.writestr("StableRetro/FrameAdvance.bin", markers)
    with pytest.raises(RuntimeError, match="FrameAdvance.bin"):
        load_movie(str(path))


def test_movie_without_frame_advance_metadata(tmp_path):
    path = tmp_path / "legacy.bk2"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Header.txt", "Platform GEN\nGameName homebrew\n")
        archive.writestr("Core.bin", b"")
        archive.writestr("Input Log.txt", "[Input]\nLogKey:#P1 B|\n|..|B|\n[/Input]")
    movie = retro.Movie(str(path))
    assert movie.step()
    assert movie.get_key(0, 0)
    assert not movie.is_frame_advance
    movie.close()


@pytest.mark.parametrize("marked", [False, True])
def test_load_movie_without_start_mode(tmp_path, marked):
    # Early pause-aware movies could omit the reset input when recorded
    # manually. A marked first input unambiguously belongs to gameplay.
    game = "Airstriker-Genesis-v0"
    with retro.make(game, render_mode="rgb_array") as env:
        initial = env.initial_state
        env.reset()
        held = np.zeros(env.action_space.shape, dtype=np.int8)
        held[env.buttons.index("RIGHT")] = 1
        env.advance_frames(action=held)
        expected = env.em.get_state()

    path = tmp_path / "legacy.bk2"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Header.txt", f"Platform GEN\nGameName {game}\n")
        archive.writestr("Core.bin", initial)
        reset = "" if marked else "|..|.|\n"
        archive.writestr(
            "Input Log.txt",
            f"[Input]\nLogKey:#P1 Right|\n{reset}|..|R|\n[/Input]",
        )
        if marked:
            archive.writestr("StableRetro/FrameAdvance.bin", b"\x01")
    env, movie, duration = load_movie(str(path))
    try:
        assert duration == 1
        playback_movie(env, movie)
        assert env.em.get_state() == expected
    finally:
        movie.close()
        env.close()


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
        env.action_to_array(action),
        env.action_to_array(value),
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


@pytest.mark.parametrize("generate_test_env", ["Dekadence-Dekadrive"], indirect=True)
def test_close_finishes_recording(generate_test_env, tmp_path):
    env = generate_test_env(info=DUMMY, scenario=DUMMY, record=str(tmp_path))
    env.reset()
    for _ in range(3):
        env.step(env.action_space.sample())
    env.close()

    movie = retro.Movie(str(tmp_path / "Dekadence-Dekadrive-poweron-000000.bk2"))
    frames = 0
    while movie.step():
        frames += 1
    movie.close()
    assert frames == 4  # the neutral reset frame and three steps
