import os
from importlib import import_module

import gymnasium as gym
import numpy as np
import pytest

if os.environ.get("STABLE_RETRO_REQUIRE_SB3") == "1":
    import_module("stable_baselines3")
else:
    pytest.importorskip("stable_baselines3")

from stable_retro.gpu.sb3 import GpuVecEnv  # noqa: E402


class Batch:
    num_envs = 2
    render_mode = "rgb_array"
    single_observation_space = gym.spaces.Box(0, 255, (1,), dtype=np.uint8)
    single_action_space = gym.spaces.MultiBinary(1)

    def __init__(self):
        self.values = np.zeros((2, 1), np.uint8)

    def reset(self, *, seed=None, mask=None):
        self.values[:] = np.where(
            np.ones((2, 1), bool) if mask is None else mask[:, None],
            0,
            self.values,
        )
        return self.values.copy(), [{"reset": i} for i in range(2)]

    def step(self, actions):
        self.values += 1
        return (
            self.values.copy(),
            np.ones(2, np.float32),
            np.array([self.values[0, 0] == 2, False]),
            np.zeros(2, bool),
            [{}, {}],
        )

    def close(self):
        pass


def test_terminal_observations_and_time_limit_bootstrapping():
    env = GpuVecEnv(Batch(), max_episode_steps=3)
    env.reset()
    actions = np.zeros((2, 1), np.uint8)
    env.step(actions)
    observations, _, dones, infos = env.step(actions)
    np.testing.assert_array_equal(observations[:, 0], [0, 2])
    np.testing.assert_array_equal(dones, [True, False])
    np.testing.assert_array_equal(infos[0]["terminal_observation"], [2])
    assert infos[0]["TimeLimit.truncated"] is False
    observations, _, dones, infos = env.step(actions)
    np.testing.assert_array_equal(observations[:, 0], [1, 0])
    np.testing.assert_array_equal(dones, [False, True])
    np.testing.assert_array_equal(infos[1]["terminal_observation"], [3])
    assert infos[1]["TimeLimit.truncated"] is True


def test_async_contract_and_explicit_unsupported_methods():
    env = GpuVecEnv(Batch())
    env.reset()
    with pytest.raises(RuntimeError, match="step_async"):
        env.step_wait()
    env.step_async(np.zeros((2, 1), np.uint8))
    with pytest.raises(RuntimeError, match="pending"):
        env.step_async(np.zeros((2, 1), np.uint8))
    env.step_wait()
    with pytest.raises(NotImplementedError):
        env.set_attr("anything", True)


@pytest.mark.parametrize("policy", ["terminal", "none"])
def test_lean_info_preserves_sb3_episode_boundaries(policy):
    class MetricsBatch(Batch):
        def __init__(self):
            super().__init__()
            self.reads = []

        def step(self, actions, *, with_info=True):
            assert not with_info
            return super().step(actions)

        def get_infos(self, indices):
            self.reads.append(tuple(indices))
            return [{"value": self.values[i, 0]} for i in indices]

    batch = MetricsBatch()
    env = GpuVecEnv(batch, max_episode_steps=3, info_policy=policy)
    env.reset()
    actions = np.zeros((2, 1), np.uint8)
    assert env.step(actions)[3] == [{}, {}]
    infos = env.step(actions)[3]
    assert infos[1] == {} and infos[0]["TimeLimit.truncated"] is False
    np.testing.assert_array_equal(infos[0]["terminal_observation"], [2])
    last = env.step(actions)[3]
    assert last[0] == {} and last[1]["TimeLimit.truncated"] is True
    np.testing.assert_array_equal(last[1]["terminal_observation"], [3])
    if policy == "terminal":
        assert infos[0]["value"] == 2 and last[1]["value"] == 3
        assert batch.reads == [(0,), (1,)]
    else:
        assert "value" not in infos[0] and "value" not in last[1] and not batch.reads
    env.close()
