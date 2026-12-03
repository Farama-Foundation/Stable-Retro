"""Atari action repeat and RGB max pooling for CPU Gymnasium and CUDA SB3 environments."""

import gymnasium as gym
import numpy as np
import torch

from stable_retro.gpu.atari2600 import Atari2600Batch
from stable_retro.gpu.sb3 import GpuVecEnv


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


class AtariFrameSkipVecEnv(GpuVecEnv):
    """Repeat actions on a gray84 Atari batch. Episode limits count raw frames."""

    def __init__(self, batch, frame_skip=4, *, max_episode_steps=None):
        _check_frame_skip(frame_skip)
        if not isinstance(batch, Atari2600Batch) or batch._image_processor is None:
            raise ValueError(
                "Atari frame skip requires an Atari2600 gray84 image batch",
            )
        super().__init__(batch, max_episode_steps=max_episode_steps)
        self.frame_skip = frame_skip
        self._pixels = torch.as_tensor(batch._native.frames_device(), device="cuda")
        self._previous = torch.empty_like(self._pixels)

    def step_wait(self):
        actions = self._take_actions()
        self.batch._check_ready()
        masks = self.batch.encode_actions(actions)
        active = np.ones(self.num_envs, dtype=bool)
        rewards = np.zeros(self.num_envs, dtype=np.float32)
        infos = [{} for _ in range(self.num_envs)]
        # Use the native emulator's stream for the copy preceding each step.
        with torch.cuda.stream(torch.cuda.default_stream(self._pixels.device)):
            for frames in range(1, self.frame_skip + 1):
                if frames > 1:
                    self._previous.copy_(self._pixels)
                result = self.batch._step_encoded(masks)
                rewards[active] += result["rewards"][active]
                self._elapsed[active] += 1
                terminated = result["dones"].astype(bool)
                ended = terminated.copy()
                if self.max_episode_steps is not None:
                    ended |= self._elapsed >= self.max_episode_steps
                # Preserve each terminal image before the remaining lanes advance.
                ended &= active
                capture = active if frames == self.frame_skip else ended
                if capture.any():
                    rgb = self._pixels
                    if frames > 1:
                        rgb = torch.maximum(self._previous, rgb, out=self._previous)
                    self.batch._image_processor.process(rgb)
                    observations = self.batch._image_processor.download()
                    for index in np.flatnonzero(capture):
                        info = dict(
                            zip(
                                self.batch.program.names,
                                map(int, result["values"][index]),
                            ),
                        )
                        info["raw_frames"] = frames
                        info["TimeLimit.truncated"] = bool(
                            ended[index] and not terminated[index],
                        )
                        if ended[index]:
                            info["terminal_observation"] = observations[index].copy()
                        infos[index] = info
                active &= ~ended
                if not active.any():
                    break
        self._reset_done(observations, ~active)
        return observations, rewards, ~active, infos

    def close(self):
        self._previous = self._pixels = None
        super().close()
