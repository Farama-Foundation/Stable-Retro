"""Optional stock Stable-Baselines3 adapter; rollouts cross the NumPy boundary."""

from contextlib import nullcontext

import numpy as np
import torch
from stable_baselines3.common.vec_env import VecEnv

from stable_retro.gpu.reference import ReferenceBatch


class GpuVecEnv(VecEnv):
    """SB3 auto-reset adapter over one GPU batch, not one subprocess per console.

    Scalar Gym wrappers and arbitrary per-console attribute mutation are not
    supported. Use SB3 vector wrappers around this adapter instead.
    """

    def __init__(self, batch, *, max_episode_steps=None, info_policy="full"):
        if info_policy not in ("full", "terminal", "none"):
            raise ValueError("info_policy must be full, terminal, or none")
        self.info_policy = info_policy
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
        actions = self._take_actions()
        options = {} if self.info_policy == "full" else {"with_info": False}
        observations, rewards, terminated, truncated, infos = self.batch.step(
            actions,
            **options,
        )
        self._elapsed += 1
        if self.max_episode_steps is not None:
            truncated |= self._elapsed >= self.max_episode_steps
        dones = terminated | truncated
        ended = np.flatnonzero(dones)
        if self.info_policy == "terminal" and ended.size:
            for index, info in zip(ended, self.batch.get_infos(ended)):
                infos[index] = info
        if self.info_policy == "full":
            for info in infos:
                info["TimeLimit.truncated"] = False
        for index in ended:
            infos[index]["TimeLimit.truncated"] = bool(
                truncated[index] and not terminated[index],
            )
            infos[index]["terminal_observation"] = observations[index].copy()
        self._reset_done(observations, dones)
        return observations, rewards, dones, infos

    def _reset_done(self, observations, dones):
        if dones.any():
            indices = np.flatnonzero(dones)
            if isinstance(self.batch, ReferenceBatch):
                reset_observations, reset_infos = self.batch.reset(
                    mask=dones,
                    selected_only=True,
                )
            else:
                reset_observations, reset_infos = self.batch.reset(mask=dones)
                reset_observations = reset_observations[indices]
                reset_infos = [reset_infos[i] for i in indices]
            observations[indices] = reset_observations
            self._elapsed[indices] = 0
            for index, info in zip(indices, reset_infos):
                self.reset_infos[index] = info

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


class ActionRepeatVecEnv(GpuVecEnv):
    """Repeat a decision up to a raw-frame limit, capturing each lane at its own boundary."""

    def __init__(self, batch, repeat, *, max_pool=False, **kwargs):
        if type(repeat) is not int or repeat < 1:
            raise ValueError("repeat must be a positive integer")
        if max_pool and batch._image_processor is None:
            raise ValueError("RGB max pooling requires gray84 observations")
        super().__init__(batch, **kwargs)
        self.repeat = repeat
        self._defer_raster = False
        self._pixels = self._previous = None
        if max_pool:
            self._pixels = torch.as_tensor(batch._rgb_device(), device="cuda")
            self._previous = torch.empty_strided(
                self._pixels.shape,
                self._pixels.stride(),
                dtype=self._pixels.dtype,
                device=self._pixels.device,
            )

    def _capture_infos(self, infos, indices, ended, terminated, frame):
        if self.info_policy != "none":
            values = indices if self.info_policy == "full" else indices[ended[indices]]
            if values.size:
                selection = None if values.size == self.num_envs else values
                for lane, info in zip(values, self.batch.get_infos(selection)):
                    infos[lane] = info
        for lane in indices:
            infos[lane]["raw_frames"] = frame
            if ended[lane] or self.info_policy == "full":
                infos[lane]["TimeLimit.truncated"] = bool(
                    ended[lane] and not terminated[lane],
                )

    def _capture_observations(self, observations, indices, previous):
        if indices.size == self.num_envs:
            return self.batch._observation(previous=previous)
        images = self.batch._observation(indices, previous)
        if observations is None:
            observations = np.empty((self.num_envs, *images.shape[1:]), images.dtype)
        observations[indices] = images
        return observations

    def step_wait(self):
        actions = self._take_actions()
        self.batch._check_ready()
        masks = self.batch._encode_native_actions(actions)
        active = np.ones(self.num_envs, dtype=bool)
        rewards = np.zeros(self.num_envs, dtype=np.float32)
        infos = [{} for _ in range(self.num_envs)]
        observations = None
        freeze = self.batch.supports_active_mask
        # Frozen lanes keep their terminal frame. Capture it at the boundary if
        # the emulator keeps advancing or max pooling needs the preceding frame.
        capture_images = self._pixels is not None or not freeze
        # The native machines and the image processor use the legacy default stream.
        stream = (
            nullcontext()
            if self._pixels is None
            else torch.cuda.stream(torch.cuda.default_stream(self._pixels.device))
        )
        with stream:
            skipped = max(0, self.repeat - 2) if self._defer_raster else 0
            if skipped:
                self.batch._native.save_repeat_start()
            for frame in range(1, self.repeat + 1):
                previous = self._previous if frame > 1 else None
                if previous is not None and (not skipped or frame > skipped + 1):
                    previous.copy_(self._pixels)
                mask = active.astype(np.uint8) if freeze and not active.all() else None
                if frame <= skipped:
                    self.batch._native.step(masks, raster=False)
                    result = self.batch._collect_step_results()
                else:
                    result = self.batch._step_encoded(masks, mask)
                rewards[active] += result["rewards"][active]
                self._elapsed[active] += 1
                terminated = result["dones"].astype(bool)
                ended = active & terminated
                if self.max_episode_steps is not None:
                    ended |= active & (self._elapsed >= self.max_episode_steps)
                capture = active if frame == self.repeat else ended
                if capture.any():
                    if skipped and frame <= skipped + 1:
                        # The first early boundary needs one or two images that
                        # were skipped. Replay the machine only so rewards and
                        # scenario baselines are evaluated once per raw frame.
                        self.batch._native.restore_repeat_start()
                        for replay_frame in range(1, frame + 1):
                            if previous is not None and replay_frame == frame:
                                previous.copy_(self._pixels)
                            self.batch._native.step(masks)
                        self.batch._check_faults()
                        skipped = 0
                    indices = np.flatnonzero(capture)
                    if capture_images:
                        observations = self._capture_observations(
                            observations,
                            indices,
                            previous,
                        )
                    self._capture_infos(infos, indices, ended, terminated, frame)
                active &= ~ended
                if not active.any():
                    break
        if not capture_images:
            observations = self.batch._observation()
        for lane in np.flatnonzero(~active):
            infos[lane]["terminal_observation"] = observations[lane].copy()
        self._reset_done(observations, ~active)
        return observations, rewards, ~active, infos

    def close(self):
        self._previous = self._pixels = None
        super().close()
