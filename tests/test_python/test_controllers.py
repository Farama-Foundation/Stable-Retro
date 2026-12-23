"""Controller bounds use bundled homebrew ROMs; no commercial ROM is needed."""

import ctypes
import gc
import pickle
import zipfile
from pathlib import Path

import numpy as np
import pytest

import stable_retro as retro
from stable_retro.wrappers import FlatAnalogActions

ROM = Path(__file__).parents[1] / "roms" / "Dekadence-Dekadrive.md"


@pytest.fixture
def emulator():
    em = retro.RetroEmulator(str(ROM))
    yield em
    del em
    gc.collect()


@pytest.fixture
def make_env(monkeypatch):
    dummy = str(Path(__file__).parents[1] / "dummy.json")
    monkeypatch.setattr(retro.data, "get_original_romfile_path", lambda *args: str(ROM))

    def create(**kwargs):
        return retro.RetroEnv(
            "homebrew",
            state=retro.State.NONE,
            info=dummy,
            scenario=dummy,
            render_mode="rgb_array",
            **kwargs,
        )

    return create


def test_experimental_analog_binding(emulator):
    assert "Experimental" in emulator.set_analog_stick.__doc__
    emulator.set_analog_stick(0.5, -1, stick=1, player=3)
    for value in (-1.1, 1.1, np.nan, np.inf):
        with pytest.raises(ValueError):
            emulator.set_analog_stick(value, 0)
        with pytest.raises(ValueError):
            emulator.set_analog_stick(0, value)
    with pytest.raises(IndexError):
        emulator.set_analog_stick(0, 0, stick=2)
    with pytest.raises(IndexError):
        emulator.set_analog_stick(0, 0, player=4)


def test_analog_requires_opt_in_and_supported_core(make_env, monkeypatch):
    with pytest.raises(ValueError, match="boolean"):
        make_env(analog="False")
    with pytest.raises(ValueError, match="unavailable for Genesis"):
        make_env(analog=True)
    monkeypatch.setitem(retro.get_system_info("Genesis"), "analog_sticks", 2)
    with make_env() as env:
        assert env.action_space.shape == (env.num_buttons,)
        with pytest.raises(ValueError, match="analog=True"):
            FlatAnalogActions(env)
        with pytest.raises(ValueError, match="analog=True"):
            env.em.set_analog_stick(1, 0)


def test_dreamcast_warns_about_button_labels(make_env, monkeypatch):
    if "Dreamcast" not in retro.data.EMU_CORES:
        pytest.skip("Flycast core is not installed")
    # Exercise Dreamcast's frontend warning with the homebrew ROM.
    monkeypatch.setattr(retro, "get_romfile_system", lambda path: "Dreamcast")
    with (
        pytest.warns(UserWarning, match="experimental.*Dreamcast button labels"),
        make_env(analog=True) as env,
    ):
        assert env.action_space["sticks"].shape == (1, 2)
        with pytest.raises(IndexError, match="action space"):
            env.em.set_analog_stick(1, 0, stick=1)


@pytest.mark.parametrize("mode", list(retro.Actions))
@pytest.mark.parametrize("num_sticks", [1, 2])
def test_experimental_analog_actions(make_env, monkeypatch, mode, num_sticks):
    # Use the homebrew core to exercise the frontend without commercial games.
    monkeypatch.setitem(retro.get_system_info("Genesis"), "analog_sticks", num_sticks)
    with pytest.warns(UserWarning, match="experimental"):
        env = make_env(analog=True, players=2, use_restricted_actions=mode)
    with env:
        assert env.action_space["sticks"].shape == (2 * num_sticks, 2)
        assert env.action_space["sticks"].dtype == np.float32
        env.reset()
        action = env.action_space.sample()
        assert len(env.action_to_array(action)) == 2
        assert len(env.get_action_meaning(action)) == 2
        assert env.step(action)[0] in env.observation_space
        payload = pickle.dumps(env)
    with (
        pytest.warns(UserWarning, match="experimental"),
        pickle.loads(payload) as restored,
    ):
        assert restored.action_space == env.action_space


def test_stick_order_and_release(make_env, monkeypatch):
    monkeypatch.setitem(retro.get_system_info("Genesis"), "analog_sticks", 2)
    held = {}
    frames = []
    set_stick = retro.RetroEmulator.set_analog_stick
    step = retro.RetroEmulator.step

    def capture_stick(em, x, y, stick, player):
        set_stick(em, x, y, stick, player)
        held[player, stick] = (x, y)

    def capture_step(em):
        frames.append([held[key] for key in sorted(held)])
        step(em)

    monkeypatch.setattr(retro.RetroEmulator, "set_analog_stick", capture_stick)
    monkeypatch.setattr(retro.RetroEmulator, "step", capture_step)
    with (
        pytest.warns(UserWarning, match="experimental"),
        make_env(
            analog=True,
            players=2,
        ) as env,
    ):
        env.reset()
        frames.clear()
        action = env.action_space.sample()
        sticks = [(1, 0), (0, -1), (0.5, 0.25), (-1, 1)]
        action["sticks"][:] = sticks
        env.step(action)
        env.advance_frames(2, action)
        env.advance_frames()
        env.step(action)
        env.reset()
        neutral = [(0, 0)] * 4
        assert frames == [sticks, sticks, sticks, neutral, sticks, neutral]
        held.clear()
        for invalid in (
            np.zeros((2, 2), np.float32),
            np.full((4, 2), np.nan, np.float32),
            np.full((4, 2), np.inf, np.float32),
            np.full((4, 2), -1.1, np.float32),
            [*sticks[:3], (1.00000001, 0)],  # Rounds to 1 in float32
            [*sticks[:3], ("0.1", 0)],
            np.ma.masked_greater(np.full((4, 2), 2, np.float32), 1),
        ):
            bad_action = dict(action, sticks=invalid)
            assert bad_action not in env.action_space
            with pytest.raises(ValueError, match="analog action"):
                env.step(bad_action)
            with pytest.raises(ValueError, match="analog action"):
                env.advance_frames(action=bad_action)
            assert not held  # A bad later row must not change an earlier stick.
        with pytest.raises(ValueError, match="analog action"):
            env.advance_frames(action=action["buttons"])
        assert len(frames) == 6
        env.step(dict(action, sticks=[(0.1, -0.2)] * 4))
        assert held[0, 0] == (float(np.float32(0.1)), float(np.float32(-0.2)))


def test_analog_rejects_incomplete_recordings(make_env, monkeypatch, tmp_path):
    monkeypatch.setitem(retro.get_system_info("Genesis"), "analog_sticks", 1)
    with pytest.warns(UserWarning), pytest.raises(ValueError, match="BK2"):
        make_env(analog=True, record=True)
    with pytest.warns(UserWarning), make_env(analog=True) as env:
        with pytest.raises(ValueError, match="BK2"):
            env.record_movie(str(tmp_path / "invalid.bk2"))
        with pytest.raises(ValueError, match="BK2"):
            env.auto_record(str(tmp_path))
    assert not list(tmp_path.iterdir())


def test_flat_analog_actions(make_env, monkeypatch):
    monkeypatch.setitem(retro.get_system_info("Genesis"), "analog_sticks", 1)
    with pytest.warns(UserWarning), make_env(analog=True, players=2) as env:
        wrapped = FlatAnalogActions(env)
        wrapped.reset()
        action = np.zeros(2 * env.num_buttons + 4, np.float32)
        action[:3] = [0, -0.25, 0.25]
        action[-4:] = [0.25, 0.5, -0.75, 1]
        assert action in wrapped.action_space
        decoded = wrapped.action(action)
        assert decoded in env.action_space
        assert np.flatnonzero(decoded["buttons"]).tolist() == [2]
        np.testing.assert_array_equal(decoded["sticks"], [[0.25, 0.5], [-0.75, 1]])
        assert wrapped.step(action)[0] in wrapped.observation_space
        assert wrapped.advance_frames(2, action) in wrapped.observation_space
        with pytest.raises(ValueError):
            wrapped.step(action[:-1])
        with pytest.raises(ValueError):
            wrapped.step([*action[:-1], 1.00000001])


def test_controller_devices_and_bounds(emulator):
    assert emulator.max_players == 4
    assert emulator.controller_devices[0][1025] == "MD Joypad 3 Button + 4-WayPlay"
    emulator.set_controller_port_device(0, 1025)
    for port in range(4):
        emulator.set_button_mask(np.ones(16, dtype=np.uint8), port)
    for port in (-1, 4, 99):
        with pytest.raises((IndexError, TypeError, RuntimeError)):
            emulator.set_button_mask(np.zeros(12, dtype=np.uint8), port)
        with pytest.raises((IndexError, TypeError)):
            emulator.set_controller_port_device(port, 1025)
    with pytest.raises(IndexError):
        emulator.set_controller_port_device(2, 1025)
    with pytest.raises(ValueError):
        emulator.set_controller_port_device(0, 9999)
    with pytest.raises(RuntimeError):
        emulator.set_button_mask(np.zeros(17, dtype=np.uint8))
    with pytest.raises(ValueError):
        emulator.set_button_mask(np.zeros((2, 6), dtype=np.uint8))
    with pytest.raises(ValueError):
        emulator.set_button_mask(np.zeros(16, dtype=np.uint8)[::2])
    snapshot = emulator.get_state()
    for _ in range(4):
        assert emulator.set_state(snapshot)
        emulator.step()
    assert emulator.controller_devices[0][1025]


@pytest.mark.parametrize("players", [0, 5, 99])
def test_movie_rejects_invalid_counts(tmp_path, players):
    with pytest.raises(ValueError):
        retro.Movie(str(tmp_path / "invalid.bk2"), True, players)


def test_state_serialization_initializes_unused_bytes(emulator):
    snapshot = emulator.get_state()
    core = ctypes.CDLL(retro.get_core_path("Genesis"))
    core.retro_serialize.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    core.retro_serialize.restype = ctypes.c_bool
    # Genesis leaves part of its fixed-size state buffer unwritten.
    expected = (ctypes.c_ubyte * len(snapshot))()
    assert core.retro_serialize(expected, len(expected))
    assert snapshot == bytes(expected)
    assert emulator.get_state() == snapshot


def test_movie_indices_and_four_player_roundtrip(tmp_path, emulator):
    path = str(tmp_path / "four.bk2")
    movie = retro.Movie(path, True, 4)
    movie.configure("homebrew", emulator)
    snapshot = emulator.get_state()
    movie.set_state(snapshot)
    for key, player in ((0, 0), (15, 3)):
        movie.set_key(key, True, player)
        assert movie.get_key(key, player)
    for key, player in ((-1, 0), (16, 0), (0, 4), (0, 99)):
        with pytest.raises(IndexError):
            movie.get_key(key, player)
        with pytest.raises(IndexError):
            movie.set_key(key, True, player)
    # Genesis records twelve buttons; first and last controller both survive.
    movie.set_key(7, True, 3)
    movie.step()
    movie.close()
    replay = retro.Movie(path)
    assert replay.players == 4
    assert replay.get_state() == snapshot
    assert replay.step()
    assert replay.get_key(0, 0) and replay.get_key(7, 3)
    replay.close()
    narrow = retro.Movie(str(tmp_path / "one.bk2"), True, 1)
    with pytest.raises(IndexError):
        narrow.get_key(0, 1)
    narrow.close()


@pytest.mark.parametrize("player", [0, 5, 999999999999999999999999999])
def test_movie_import_rejects_invalid_players(tmp_path, player):
    path = tmp_path / "bad.bk2"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Header.txt", "Platform GEN\nGameName homebrew\n")
        archive.writestr("Core.bin", b"")
        archive.writestr(
            "Input Log.txt",
            f"[Input]\nLogKey:#Reset|Power|#P{player} B|\n|..|B|\n",
        )
    with pytest.raises((ValueError, IndexError)):
        retro.Movie(str(path))


@pytest.mark.parametrize("players", [-1, 0, 5, True, 1.5, None])
def test_env_rejects_invalid_players_before_rom_lookup(players):
    with pytest.raises(ValueError, match="players"):
        retro.RetroEnv("does-not-exist", players=players)


@pytest.mark.parametrize("players", [1, 2, 3, 4])
def test_env_multibinary_scalar_reward_and_reset(make_env, players):
    env = make_env(
        players=players,
        controller_devices={0: 1025} if players > 2 else None,
    )
    try:
        observation, info = env.reset()
        assert observation in env.observation_space and isinstance(info, dict)
        assert env.action_space.shape == (12 * players,)
        assert env.multi_rewards is False
        for _ in range(2):
            observation, reward, terminated, truncated, info = env.step(
                np.zeros(12 * players, dtype=np.int8),
            )
            assert observation in env.observation_space
            assert isinstance(reward, float)
            assert isinstance(terminated, bool) and isinstance(truncated, bool)
            env.reset()
    finally:
        env.close()


@pytest.mark.parametrize(
    "actions",
    [
        retro.Actions.ALL,
        retro.Actions.FILTERED,
        retro.Actions.DISCRETE,
        retro.Actions.MULTI_DISCRETE,
    ],
)
def test_four_player_action_spaces_and_rewards(make_env, actions):
    env = make_env(
        players=4,
        controller_devices={0: 1025},
        use_restricted_actions=actions,
    )
    try:
        env.reset()
        action = env.action_space.sample()
        assert len(env.action_to_array(action)) == 4
        observation, reward, terminated, truncated, info = env.step(action)
        assert observation in env.observation_space
        assert isinstance(reward, float)
        if actions == retro.Actions.DISCRETE:
            assert env.action_space.n == (
                np.prod([len(group) for group in env.button_combos]) ** 4
            )
        elif actions == retro.Actions.MULTI_DISCRETE:
            assert (
                env.action_space.nvec.tolist()
                == [len(group) for group in env.button_combos] * 4
            )
        else:
            assert env.action_space.shape == (env.num_buttons * 4,)
        env.multi_rewards = True
        _, reward, _, _, _ = env.step(action)
        assert isinstance(reward, list) and len(reward) == 4
        assert all(isinstance(value, float) for value in reward)
    finally:
        env.close()


def test_controller_devices_pickle_roundtrip(make_env):
    env = make_env(players=4, controller_devices={0: 1025})
    try:
        env.reset()
        serialized = pickle.dumps(env)
    finally:
        env.close()
    restored = pickle.loads(serialized)
    try:
        assert restored.players == 4
        assert restored._ezpickle_kwargs == env._ezpickle_kwargs
        assert restored._ezpickle_args[-1] == {0: 1025}
        observation, _ = restored.reset()
        assert observation in restored.observation_space
        _, reward, _, _, _ = restored.step(np.zeros(48, dtype=np.int8))
        assert isinstance(reward, float)
    finally:
        restored.close()


@pytest.mark.parametrize("players", [1, 2, 3, 4])
def test_multidiscrete_player_channels(make_env, players):
    env = make_env(
        players=players,
        controller_devices={0: 1025} if players > 2 else None,
        use_restricted_actions=retro.Actions.MULTI_DISCRETE,
    )
    try:
        num_combos = len(env.button_combos)
        action = np.zeros(num_combos * players, dtype=np.int64)
        for player in range(players):
            for group, combos in enumerate(env.button_combos):
                action[player * num_combos + group] = (player + group) % len(combos)
        masks = env.action_to_array(action)
        assert len(masks) == players
        for player, mask in enumerate(masks):
            expected = 0
            for group, combos in enumerate(env.button_combos):
                expected |= combos[action[player * num_combos + group]]
            assert mask.tolist() == [
                (expected >> button) & 1 for button in range(env.num_buttons)
            ]
    finally:
        env.close()


def test_invalid_device_releases_emulator(make_env):
    with pytest.raises(ValueError, match="not advertised"):
        make_env(players=4, controller_devices={0: 9999})
    env = make_env()
    try:
        observation, _ = env.reset()
        assert observation in env.observation_space
    finally:
        env.close()
