"""Train stock PPO on Pong's 210x160 video with optional action repeat."""

import argparse
import json
import time
from functools import partial
from pathlib import Path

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
from scripts.benchmark_sonic_ppo import TimedPPO, weight_digest
from stable_retro.gpu.atari_wrappers import AtariFrameSkip, AtariFrameSkipVecEnv
from stable_retro.gpu.sb3 import GpuVecEnv

GAME = "Pong-Atari2600-v0"
LIMIT = 30_000


def cpu_game(frame_skip=1, max_episode_steps=LIMIT):
    cv2.setNumThreads(1)
    env = gym.wrappers.TimeLimit(
        retro.make(GAME, state="Start", render_mode="rgb_array"),
        max_episode_steps=max_episode_steps,
    )
    if frame_skip != 1:
        env = AtariFrameSkip(env, frame_skip)
    return WarpFrame(env)


def pong_batch(
    emulator,
    num_envs,
    frame_skip=1,
    max_episode_steps=LIMIT,
    *,
    info_policy="full",
):
    if emulator == "cpu":
        make_env = partial(cpu_game, frame_skip, max_episode_steps)
        return SubprocVecEnv([make_env] * num_envs, start_method="fork")
    batch = retro.make_vec(
        GAME,
        num_envs,
        obs_type=retro.Observations.IMAGE,
        image_format="gray84",
    )
    if frame_skip == 1:
        return GpuVecEnv(
            batch,
            max_episode_steps=max_episode_steps,
            info_policy=info_policy,
        )
    return AtariFrameSkipVecEnv(
        batch,
        frame_skip,
        max_episode_steps=max_episode_steps,
        info_policy=info_policy,
    )


class PaddleControls(VecEnvWrapper):
    """Expose neutral, up and down, and keep raw CPU scenario scores."""

    def __init__(self, env):
        super().__init__(env, action_space=gym.spaces.Discrete(3))
        self.raw_frames = 0
        self.matches = []
        self.truncations = 0

    def reset(self):
        return self.venv.reset()

    def step_async(self, actions):
        actions = np.asarray(actions)
        buttons = np.zeros((self.num_envs, 8), np.uint8)
        buttons[:, 4] = actions == 1
        buttons[:, 5] = actions == 2
        self.venv.step_async(buttons)

    def step_wait(self):
        obs, rewards, dones, infos = self.venv.step_wait()
        self.raw_frames += sum(info.get("raw_frames", 1) for info in infos)
        for i in np.flatnonzero(dones):
            info = infos[i]
            if info["TimeLimit.truncated"]:
                self.truncations += 1
            else:
                self.matches.append(int(info["score2"]) - int(info["score1"]))
        return obs, rewards, dones, infos


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("emulator", choices=("cpu", "cuda"))
    parser.add_argument("num_envs", type=int)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--rollouts",
        type=int,
        default=3,
        help="Timed updates after one warm-up",
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--frame-skip",
        type=int,
        default=1,
        help="Maximum raw frames per decision",
    )
    parser.add_argument(
        "--info-policy",
        choices=("full", "terminal"),
        default="full",
        help="CUDA scenario info returned to SB3",
    )
    args = parser.parse_args()
    if args.emulator == "cpu" and args.info_policy != "full":
        parser.error("--info-policy terminal requires the CUDA emulator")
    if min(args.num_envs, args.rollouts, args.frame_skip) < 1:
        parser.error("num_envs, rollouts and frame-skip must be positive")
    args.output.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(1)
    controls = PaddleControls(
        pong_batch(
            args.emulator,
            args.num_envs,
            args.frame_skip,
            info_policy=args.info_policy,
        ),
    )
    env = VecTransposeImage(VecFrameStack(controls, 4, channels_order="last"))
    try:
        if not torch.cuda.is_available():
            raise RuntimeError(
                "Pong timings use the same CUDA policy on both emulators",
            )
        torch.set_num_threads(4)
        model = TimedPPO(
            "CnnPolicy",
            env,
            device="cuda",
            seed=args.seed,
            n_steps=128,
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
        rollout = 128 * args.num_envs

        raw_frames_at_warmup = 0

        def progress(local, _):
            nonlocal raw_frames_at_warmup
            if model.num_timesteps == rollout:
                raw_frames_at_warmup = controls.raw_frames
            if (
                local["n_steps"] + 1 == model.n_steps
                and len(model.update_ends) % 5 == 0
            ):
                print(
                    f"Collected {model.num_timesteps:,} transitions, {len(controls.matches)} complete matches",
                    flush=True,
                )
            return True

        start = time.perf_counter()
        model.learn(total_timesteps=rollout * (args.rollouts + 1), callback=progress)
        elapsed = time.perf_counter() - start
        seconds = np.diff(model.update_ends)
        final = weight_digest(model.policy)
        if len(seconds) != args.rollouts or initial == final:
            raise RuntimeError("Incomplete PPO updates")
        model.save(args.output / "policy")
        restored = PPO.load(args.output / "policy.zip", device="cuda")
        if weight_digest(restored.policy) != final:
            raise RuntimeError("Checkpoint reload mismatch")
        result = dict(
            emulator=args.emulator,
            info_policy=args.info_policy,
            num_envs=args.num_envs,
            rollout_size=rollout,
            transitions=model.num_timesteps,
            measured_steps=rollout * args.rollouts,
            frame_skip=args.frame_skip,
            raw_frames=controls.raw_frames,
            measured_raw_frames=controls.raw_frames - raw_frames_at_warmup,
            raw_frames_per_second=(controls.raw_frames - raw_frames_at_warmup)
            / seconds.sum(),
            steps_per_second=rollout * args.rollouts / seconds.sum(),
            wall_seconds=elapsed,
            rollout_rates=(rollout / seconds).tolist(),
            raw_match_returns=controls.matches,
            natural_episodes=len(controls.matches),
            truncations=controls.truncations,
            initial_weights_sha256=initial,
            final_weights_sha256=final,
            seed=args.seed,
        )
        (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        print(
            f"{result['steps_per_second']:.1f} decisions/s, {result['raw_frames_per_second']:.1f} raw frames/s, {len(controls.matches)} matches, {controls.truncations} truncations",
            flush=True,
        )
    finally:
        env.close()


if __name__ == "__main__":
    main()
