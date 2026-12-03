"""Optional stock Stable-Baselines3 adapter; rollouts cross the NumPy boundary."""

import numpy as np
from stable_baselines3.common.vec_env import VecEnv


class GpuVecEnv(VecEnv):
    """SB3 auto-reset adapter over one GPU batch, not one subprocess per console.

    Scalar Gym wrappers and arbitrary per-console attribute mutation are not
    supported. Use SB3 vector wrappers around this adapter instead.
    """

    def __init__(self, batch, *, max_episode_steps=None):
        if max_episode_steps is not None and (
            isinstance(max_episode_steps, bool)
            or not isinstance(max_episode_steps, int)
            or max_episode_steps < 1
        ):
            raise ValueError("max_episode_steps must be a positive integer")
        self.batch = batch
        self.max_episode_steps = max_episode_steps
        self._elapsed = np.zeros(batch.num_envs, dtype=np.int64)
        self._actions = None
        super().__init__(
            batch.num_envs,
            batch.single_observation_space,
            batch.single_action_space,
        )

    def reset(self):
        if any(self._options):
            raise NotImplementedError("GPU reset options are unsupported")
        self._actions = None
        observations, self.reset_infos = self.batch.reset(seed=self._seeds[0])
        self._elapsed[:] = 0
        self._reset_seeds()
        self._reset_options()
        return observations

    def step_async(self, actions):
        if self._actions is not None:
            raise RuntimeError("A GPU vector step is already pending")
        self._actions = np.array(actions, copy=True)

    def _take_actions(self):
        if self._actions is None:
            raise RuntimeError("Call step_async() before step_wait()")
        actions, self._actions = self._actions, None
        return actions

    def step_wait(self):
        observations, rewards, terminated, truncated, infos = self.batch.step(
            self._take_actions(),
        )
        self._elapsed += 1
        if self.max_episode_steps is not None:
            truncated |= self._elapsed >= self.max_episode_steps
        dones = terminated | truncated
        for index in range(self.num_envs):
            infos[index]["TimeLimit.truncated"] = bool(
                truncated[index] and not terminated[index],
            )
            if dones[index]:
                infos[index]["terminal_observation"] = observations[index].copy()
        self._reset_done(observations, dones)
        return observations, rewards, dones, infos

    def _reset_done(self, observations, dones):
        if dones.any():
            reset_observations, reset_infos = self.batch.reset(mask=dones)
            observations[dones] = reset_observations[dones]
            self._elapsed[dones] = 0
            for index in np.flatnonzero(dones):
                self.reset_infos[index] = reset_infos[index]

    def close(self):
        self._actions = None
        self.batch.close()

    def get_attr(self, attr_name, indices=None):
        if attr_name.startswith("_"):
            raise AttributeError(attr_name)
        value = getattr(self.batch, attr_name)
        return [value for _ in self._get_indices(indices)]

    def set_attr(self, attr_name, value, indices=None):
        raise NotImplementedError(
            "Per-console mutation is unsupported; configure the GPU batch when creating it",
        )

    def env_method(self, method_name, *method_args, indices=None, **method_kwargs):
        if method_name not in ("get_ram", "render") or method_args or method_kwargs:
            raise NotImplementedError(
                f"GPU vector env_method does not support {method_name}",
            )
        values = getattr(self.batch, method_name)()
        return [values[index].copy() for index in self._get_indices(indices)]

    def env_is_wrapped(self, wrapper_class, indices=None):
        return [False for _ in self._get_indices(indices)]

    def get_images(self):
        return list(self.batch.render())
