"""Measure Sonic PPO throughput on CPU or CUDA emulators with the same CUDA policy."""

import argparse
import hashlib
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import gymnasium as gym
import numpy as np
import torch
from stable_baselines3 import PPO
from stable_baselines3.common.atari_wrappers import WarpFrame
from stable_baselines3.common.vec_env import (
    SubprocVecEnv,
    VecEnvWrapper,
    VecFrameStack,
    VecTransposeImage,
)

import stable_retro as retro
from stable_retro.gpu.sb3 import GpuVecEnv

GAME = "SonicTheHedgehog-Genesis-v0"
STATE = "GreenHillZone.Act1"
ROLLOUT_STEPS = 128
BUTTONS = retro.get_system_info("Genesis")["buttons"]


def cpu_env():
    cv2.setNumThreads(1)
    env = retro.make(
        GAME,
        state=STATE,
        obs_type=retro.Observations.IMAGE,
        use_restricted_actions=retro.Actions.FILTERED,
        render_mode="rgb_array",
    )
    return gym.wrappers.TimeLimit(WarpFrame(env), max_episode_steps=4500)


class SonicControls(VecEnvWrapper):
    """Expose horizontal movement and jump, and return sign-clipped rewards."""

    def __init__(self, env):
        super().__init__(env, action_space=gym.spaces.MultiDiscrete([3, 2]))

    def reset(self):
        return self.venv.reset()

    def step_async(self, actions):
        buttons = np.zeros((self.num_envs, len(BUTTONS)), dtype=np.uint8)
        buttons[:, BUTTONS.index("LEFT")] = actions[:, 0] == 1
        buttons[:, BUTTONS.index("RIGHT")] = actions[:, 0] == 2
        buttons[:, BUTTONS.index("B")] = actions[:, 1]
        self.venv.step_async(buttons)

    def step_wait(self):
        observations, rewards, dones, infos = self.venv.step_wait()
        return observations, np.sign(rewards), dones, infos


class TimedPPO(PPO):
    def train(self):
        super().train()
        torch.cuda.synchronize()
        self.update_ends.append(time.perf_counter())
        if not np.isfinite(self.logger.name_to_value["train/loss"]):
            raise RuntimeError("Nonfinite PPO loss")


def weight_digest(policy):
    digest = hashlib.sha256()
    for name, value in policy.state_dict().items():
        digest.update(name.encode())
        digest.update(value.detach().cpu().contiguous().numpy().tobytes())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("emulator", choices=("cpu", "cuda"))
    parser.add_argument("num_envs", type=int)
    parser.add_argument(
        "--rollouts",
        type=int,
        default=3,
        help="Timed rollouts after one warm-up rollout",
    )
    args = parser.parse_args()
    if args.num_envs < 1 or args.rollouts < 1:
        parser.error("num_envs and rollouts must be positive")

    cv2.setNumThreads(1)
    if args.emulator == "cpu":
        env = SubprocVecEnv([cpu_env] * args.num_envs, start_method="fork")
    else:
        batch = retro.make_vec(
            GAME,
            args.num_envs,
            state=STATE,
            obs_type=retro.Observations.IMAGE,
            image_format="gray84",
            use_restricted_actions=retro.Actions.FILTERED,
        )
        env = GpuVecEnv(batch, max_episode_steps=4500)
    try:
        if not torch.cuda.is_available():
            raise RuntimeError("Both emulator timings require a CUDA policy")
        torch.set_num_threads(4)
        env = VecTransposeImage(
            VecFrameStack(SonicControls(env), 4, channels_order="last"),
        )
        model = TimedPPO(
            "CnnPolicy",
            env,
            device="cuda",
            seed=42,
            n_steps=ROLLOUT_STEPS,
            batch_size=256,
            n_epochs=4,
            learning_rate=2.5e-4,
            gamma=0.99,
            gae_lambda=0.95,
            clip_range=0.1,
            ent_coef=0.01,
        )
        model.update_ends = []
        initial = weight_digest(model.policy)
        rollout_size = ROLLOUT_STEPS * args.num_envs
        model.learn(total_timesteps=rollout_size * (1 + args.rollouts))
        # Adjacent update completions bound a full collection and training cycle.
        seconds = np.diff(model.update_ends)
        if len(seconds) != args.rollouts:
            raise RuntimeError("Unexpected number of completed PPO rollouts")
        final = weight_digest(model.policy)
        if final == initial:
            raise RuntimeError("PPO did not update the policy")
        with TemporaryDirectory() as directory:
            checkpoint = Path(directory) / "sonic.zip"
            model.save(checkpoint)
            restored = PPO.load(checkpoint, device="cuda")
            if weight_digest(restored.policy) != final:
                raise RuntimeError("Reloaded policy weights differ")
        measured = args.rollouts * rollout_size
        print(
            json.dumps(
                {
                    "emulator": args.emulator,
                    "num_envs": args.num_envs,
                    "measured_steps": measured,
                    "seconds": float(seconds.sum()),
                    "steps_per_second": float(measured / seconds.sum()),
                    "rollout_rates": (rollout_size / seconds).tolist(),
                    "initial_weights_sha256": initial,
                    "final_weights_sha256": final,
                },
                indent=2,
            ),
        )
    finally:
        env.close()


if __name__ == "__main__":
    main()
