"""Atari action repeat and RGB max pooling for CPU Gymnasium and CUDA SB3 environments."""

import gymnasium as gym
import numpy as np

from stable_retro.gpu.atari2600 import Atari2600Batch
from stable_retro.gpu.sb3 import ActionRepeatVecEnv


def _check_frame_skip(frame_skip):
    if type(frame_skip) is not int or frame_skip < 1:
        raise ValueError("frame_skip must be a positive integer")


class AtariFrameSkip(gym.Wrapper):
    """Repeat an action through the episode boundary and pool the last two RGB frames."""

    def __init__(self, env, frame_skip=4):
        _check_frame_skip(frame_skip)
        super().__init__(env)
        self.frame_skip = frame_skip

    def step(self, action):
        total_reward = 0.0
        current = None
        for frames in range(1, self.frame_skip + 1):
            previous = None if current is None else current.copy()
            current, reward, terminated, truncated, info = self.env.step(action)
            total_reward += reward
            if terminated or truncated:
                break
        pooled = current if previous is None else np.maximum(previous, current)
        return (
            pooled,
            total_reward,
            terminated,
            truncated,
            dict(info, raw_frames=frames),
        )


class AtariFrameSkipVecEnv(ActionRepeatVecEnv):
    """Repeat actions on a gray84 Atari batch. Episode limits count raw frames.

    Deferred rasterization skips frames that do not contribute to max pooling.
    Set `defer_raster=False` to render every frame and avoid the replay buffer.
    """

    def __init__(
        self,
        batch,
        frame_skip=4,
        *,
        max_episode_steps=None,
        info_policy="full",
        defer_raster=True,
    ):
        _check_frame_skip(frame_skip)
        if not isinstance(batch, Atari2600Batch) or batch._image_processor is None:
            raise ValueError(
                "Atari frame skip requires an Atari2600 gray84 image batch",
            )
        super().__init__(
            batch,
            frame_skip,
            max_pool=True,
            max_episode_steps=max_episode_steps,
            info_policy=info_policy,
        )
        self._defer_raster = defer_raster

    @property
    def frame_skip(self):
        return self.repeat

    @frame_skip.setter
    def frame_skip(self, value):
        _check_frame_skip(value)
        self.repeat = value
