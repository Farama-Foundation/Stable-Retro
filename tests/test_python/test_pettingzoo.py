import json
import pickle
from contextlib import closing
from importlib import import_module
from pathlib import Path

import numpy as np
import pytest

import stable_retro as retro

pettingzoo = pytest.importorskip("pettingzoo", minversion="1.27.0")
integration = import_module("stable_retro.pettingzoo")

FIXTURES = Path(__file__).parents[1]


@pytest.fixture
def make_env(monkeypatch, tmp_path):
    rom = FIXTURES / "roms" / "Dekadence-Dekadrive.md"
    monkeypatch.setattr(retro.data, "get_romfile_path", lambda *args: str(rom))
    scenario = tmp_path / "scenario.json"
    scenario.write_text(
        json.dumps(
            {
                "actions": [[[], ["B"]], [[], ["UP"], ["DOWN"]]],
                "rewards": [{"time": {"reward": 1}}, {"time": {"reward": -2}}],
                "crops": [[0, 0, 0, 0], [8, 4, 32, 20]],
            },
        ),
    )

    def make(**kwargs):
        return pettingzoo.make(
            "parallel",
            "stable-retro/Retro-v0",
            game="homebrew",
            state=retro.State.NONE,
            info=str(FIXTURES / "dummy.json"),
            scenario=str(scenario),
            **kwargs,
        )

    return make


def test_registry_only():
    env_id = "stable-retro/Retro-v0"
    assert not hasattr(integration, "RetroParallelEnv")
    assert env_id not in pettingzoo.aec_registry
    assert env_id in pettingzoo.parallel_registry


def test_parallel_api(make_env):
    from pettingzoo.test import parallel_api_test

    with closing(make_env()) as env:
        parallel_api_test(env, num_cycles=5)


@pytest.mark.parametrize("players", [2, 4])
def test_pickle_roundtrip_preserves_multiplayer_configuration(make_env, players):
    with closing(
        make_env(
            players=players,
            controller_devices={0: 1025},
            max_cycles=1,
            obs_type=retro.Observations.RAM,
            use_restricted_actions=retro.Actions.DISCRETE,
        ),
    ) as env:
        env.reset()
        payload = pickle.dumps(env)

    with closing(pickle.loads(payload)) as restored:
        observations, _ = restored.reset()
        actions = {f"player_{i}": 0 for i in range(players)}
        obs, rewards, terminated, truncated, _ = restored.step(actions)
        assert rewards == {
            f"player_{i}": reward
            for i, reward in enumerate([1.0, -2.0, 0.0, 0.0][:players])
        }
        for agent in actions:
            assert observations[agent].ndim == 1
            assert restored.observation_space(agent).contains(obs[agent])
        assert not any(terminated.values())
        assert all(truncated.values())
        assert not restored.agents


@pytest.mark.parametrize("mode", list(retro.Actions))
def test_actions_and_rewards_follow_controller_order(make_env, monkeypatch, mode):
    joint_actions = []
    retro_step = retro.RetroEnv.step

    def capture_step(self, action):
        joint_actions.append(action)
        return retro_step(self, action)

    monkeypatch.setattr(retro.RetroEnv, "step", capture_step)
    with closing(make_env(use_restricted_actions=mode)) as env:
        env.reset()
        p0, p1 = env.agents
        space = env.action_space(p0)
        if mode == retro.Actions.DISCRETE:
            assert space.n == 6
            first, second = 1, 2
            expected = 13
        elif mode == retro.Actions.MULTI_DISCRETE:
            assert sorted(space.nvec) == [2, 3]
            first, second = [1, 0], [0, 1]
            expected = first + second
            with pytest.raises(ValueError, match="Invalid action for player_0"):
                env.step({p0: [0.5, 0], p1: second})
        else:
            first = np.zeros(space.shape, dtype=space.dtype)
            second = first.copy()
            first[0] = 1
            second[1] = 1
            expected = np.concatenate([first, second])

        with pytest.raises(ValueError, match="exactly one action"):
            env.step({p0: first})
        _, rewards, _, _, _ = env.step({p1: second, p0: first})
        assert len(joint_actions) == 1
        np.testing.assert_array_equal(joint_actions[0], expected)
        assert rewards == {p0: 1.0, p1: -2.0}


@pytest.mark.parametrize("mode", list(retro.Actions))
def test_analog_actions_follow_controller_order(make_env, monkeypatch, mode):
    monkeypatch.setitem(retro.get_system_info("Genesis"), "analog_sticks", 1)
    with (
        pytest.warns(UserWarning, match="experimental"),
        closing(
            make_env(analog=True, use_restricted_actions=mode),
        ) as env,
    ):
        env.reset()
        p0, p1 = env.agents
        actions = {p: env.action_space(p).sample() for p in (p1, p0)}
        actions[p0]["sticks"][:] = [[0.5, -1]]
        actions[p1]["sticks"][:] = [[0, 0.25]]
        joint = env._joint_action(actions)
        assert joint in env._env.action_space
        np.testing.assert_array_equal(joint["sticks"], [[0.5, -1], [0, 0.25]])
        env.step(actions)
        actions[p1]["sticks"] = [[0, 1.00000001]]
        with pytest.raises(ValueError, match="Invalid action for player_1"):
            env.step(actions)


def test_image_observations_use_each_players_crop(make_env):
    with closing(make_env(render_mode="rgb_array")) as env:
        observations, _ = env.reset()
        p0, p1 = env.agents
        actions = {p: env.action_space(p).sample() for p in env.agents}
        next_observations, *_ = env.step(actions)
        for obs in (observations, next_observations):
            assert all(env.observation_space(p).contains(obs[p]) for p in env.agents)
            np.testing.assert_array_equal(obs[p1], obs[p0][4:24, 8:40])
        np.testing.assert_array_equal(env.render(), next_observations[p0])


@pytest.mark.parametrize("rotation", [0, 1])
def test_resolution_changes_preserve_player_views(make_env, monkeypatch, rotation):
    frame = np.zeros((30, 40, 3), dtype=np.uint8)
    monkeypatch.setattr(retro.RetroEmulator, "get_screen", lambda self: frame)
    monkeypatch.setattr(retro.RetroEmulator, "get_rotation", lambda self: rotation)
    monkeypatch.setattr(
        retro.RetroEmulator,
        "get_resolution",
        lambda self: frame.shape[1::-1],
    )
    with closing(make_env()) as env:
        p0, p1 = env.possible_agents
        # Change video mode between construction and reset, then again mid-episode.
        frame = np.arange(60 * 80 * 3, dtype=np.uint8).reshape(60, 80, 3)
        obs, _ = env.reset()
        np.testing.assert_array_equal(obs[p0], np.rot90(frame, rotation)[::2, ::2])
        np.testing.assert_array_equal(obs[p1], np.rot90(frame[4:24, 8:40], rotation))

        frame = np.full((3, 4, 3), 91, dtype=np.uint8)
        actions = {agent: env.action_space(agent).sample() for agent in env.agents}
        obs, *_ = env.step(actions)
        assert all(env.observation_space(p).contains(obs[p]) for p in env.agents)
        assert np.all(obs[p0] == 91)
        assert np.all(obs[p1] == 0)


def test_reset_restores_power_on_ram_after_truncation(make_env):
    with closing(make_env(max_cycles=120, obs_type=retro.Observations.RAM)) as env:
        first, _ = env.reset(seed=42)
        actions = {
            p: np.zeros(env.action_space(p).shape, dtype=np.int8) for p in env.agents
        }
        for _ in range(120):
            last, _, _, truncated, _ = env.step(actions)
        assert all(truncated.values())
        assert not np.array_equal(first["player_0"], last["player_0"])
        restarted, _ = env.reset(seed=42)
        for agent in env.agents:
            np.testing.assert_array_equal(restarted[agent], first[agent])


def test_human_render_returns_none(make_env, monkeypatch):
    render_calls = []

    def render(self):
        render_calls.append(self.render_mode)
        return True

    monkeypatch.setattr(retro.RetroEnv, "render", render)
    with closing(make_env(render_mode="human")) as env:
        env.reset()
        render_calls.clear()
        assert env.render() is None
        assert render_calls == ["human"]


@pytest.mark.parametrize("game_over", [False, True])
def test_episode_end_and_reset(make_env, monkeypatch, game_over):
    compute_step = retro.RetroEnv.compute_step

    def compute_with_done(self):
        rewards, _, info = compute_step(self)
        return rewards, game_over, info

    monkeypatch.setattr(retro.RetroEnv, "compute_step", compute_with_done)
    with closing(make_env(max_cycles=1, obs_type=retro.Observations.RAM)) as env:
        observations, infos = env.reset(seed=42)
        agents = env.possible_agents
        p0, p1 = agents
        np.testing.assert_array_equal(observations[p0], observations[p1])
        assert set(infos) == set(agents)

        actions = {agent: env.action_space(agent).sample() for agent in agents}
        obs, rewards, terminated, truncated, infos = env.step(actions)
        assert all(
            env.observation_space(agent).contains(obs[agent]) for agent in agents
        )
        assert rewards == {p0: 1.0, p1: -2.0}
        assert terminated == dict.fromkeys(agents, game_over)
        assert truncated == dict.fromkeys(agents, not game_over)
        assert set(infos) == set(agents)
        assert not env.agents
        with pytest.raises(RuntimeError, match="reset"):
            env.step({})
        env.reset()
        assert env.agents == agents
