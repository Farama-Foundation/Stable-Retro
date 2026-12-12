"""Train and reload PPO using Battle Bull's original score and three-life scenario."""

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
    VecFrameStack,
    VecTransposeImage,
)

import stable_retro as retro
from scripts.benchmark_sonic_ppo import TimedPPO, weight_digest
from stable_retro.gpu.gameboy import GAME
from stable_retro.gpu.sb3 import ActionRepeatVecEnv


class BattleBullControls(gym.Wrapper):
    """Hold one d-pad direction and the two independent face buttons."""

    def __init__(self, env, repeat):
        super().__init__(env)
        self.repeat = repeat
        self.action_space = gym.spaces.MultiDiscrete([5, 2, 2])

    def step(self, action):
        direction, b, a = action
        buttons = np.zeros(9, dtype=np.uint8)
        if direction:
            buttons[3 + direction] = 1
        buttons[0], buttons[8] = b, a
        total = 0.0
        for frames in range(1, self.repeat + 1):
            obs, reward, terminated, truncated, info = self.env.step(buttons)
            total += reward
            if terminated or truncated:
                break
        return obs, total, terminated, truncated, dict(info, raw_frames=frames)


def cpu_game(repeat):
    cv2.setNumThreads(1)
    env = retro.make(GAME, render_mode="rgb_array")
    env = gym.wrappers.TimeLimit(env, max_episode_steps=10000)
    return WarpFrame(BattleBullControls(env, repeat))


class BattleBullVecEnv(ActionRepeatVecEnv):
    """Map the policy's direction and two face buttons to the Game Boy joypad."""

    def __init__(self, count, repeat, *, info_policy="full", mix_audio=True):
        batch = retro.make_vec(
            GAME,
            count,
            obs_type=retro.Observations.IMAGE,
            image_format="gray84",
            mix_audio=mix_audio,
        )
        super().__init__(
            batch,
            repeat,
            max_episode_steps=10000,
            info_policy=info_policy,
        )
        self.action_space = gym.spaces.MultiDiscrete([5, 2, 2])

    def step_async(self, controls):
        direction, b, a = np.asarray(controls).T
        buttons = np.zeros((self.num_envs, 9), dtype=np.uint8)
        moving = np.flatnonzero(direction)
        buttons[moving, 3 + direction[moving]] = 1
        buttons[:, 0], buttons[:, 8] = b, a
        super().step_async(buttons)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("emulator", choices=("cpu", "cuda"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--num-envs", type=int, default=8)
    parser.add_argument("--rollouts", type=int, default=12)
    parser.add_argument("--repeat", type=int, default=12)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--info-policy",
        choices=("full", "terminal"),
        default="full",
        help="CUDA scenario info returned to SB3",
    )
    parser.add_argument(
        "--no-audio-mix",
        action="store_true",
        help="Skip generating unused PCM output on the CUDA backend",
    )
    args = parser.parse_args()
    if args.emulator == "cpu" and args.no_audio_mix:
        parser.error("--no-audio-mix requires the CUDA emulator")
    if args.emulator == "cpu" and args.info_policy != "full":
        parser.error("--info-policy terminal requires the CUDA emulator")
    if min(args.num_envs, args.repeat, args.rollouts) < 1:
        parser.error("num-envs, repeat and rollouts must be positive")
    args.output.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(2)
    if args.emulator == "cpu":
        env = SubprocVecEnv(
            [partial(cpu_game, args.repeat)] * args.num_envs,
            start_method="fork",
        )
    else:
        env = BattleBullVecEnv(
            args.num_envs,
            args.repeat,
            info_policy=args.info_policy,
            mix_audio=not args.no_audio_mix,
        )
    env = VecTransposeImage(VecFrameStack(env, 4, channels_order="last"))
    rollout_size = 128 * args.num_envs
    if not torch.cuda.is_available():
        env.close()
        raise RuntimeError(
            "Battle Bull timings require a CUDA policy on both emulator backends",
        )
    episodes = []
    raw_frames = rewarding = warmup_frames = 0
    first_reward_frame = None

    def progress(local, _):
        nonlocal raw_frames, rewarding, warmup_frames, first_reward_frame
        raw_frames += sum(info["raw_frames"] for info in local["infos"])
        rewarding += int(np.count_nonzero(local["rewards"]))
        if rewarding and first_reward_frame is None:
            first_reward_frame = raw_frames
        if model.num_timesteps == rollout_size:
            warmup_frames = raw_frames
        for i in np.flatnonzero(local["dones"]):
            info = local["infos"][i]
            episodes.append(
                {
                    "score": info["score"],
                    "lives": info["lives"],
                    "enemies_remaining": info["enemies_remaining"],
                    "truncated": info["TimeLimit.truncated"],
                },
            )
        if model.num_timesteps % (rollout_size * 10) == 0:
            print(
                f"{model.num_timesteps:,} decisions, {len(episodes)} episodes, {rewarding} rewarding decisions",
                flush=True,
            )
        return True

    try:
        model = TimedPPO(
            "CnnPolicy",
            env,
            device="cuda",
            seed=args.seed,
            n_steps=128,
            batch_size=min(256, rollout_size),
            n_epochs=4,
            learning_rate=2.5e-4,
            ent_coef=0.01,
        )
        model.update_ends = []
        initial = weight_digest(model.policy)
        start = time.perf_counter()
        model.learn(
            total_timesteps=rollout_size * (args.rollouts + 1),
            callback=progress,
        )
        elapsed = time.perf_counter() - start
        durations = np.diff(model.update_ends)
        final = weight_digest(model.policy)
        model.save(args.output / "policy")
        loaded = PPO.load(args.output / "policy", device="cuda")
        if (
            len(durations) != args.rollouts
            or initial == final
            or final != weight_digest(loaded.policy)
        ):
            raise RuntimeError("Incomplete PPO update or checkpoint reload")
        report = dict(
            initial_weights_sha256=initial,
            final_weights_sha256=final,
            emulator=args.emulator,
            info_policy=args.info_policy,
            policy_device="cuda",
            mix_audio=not args.no_audio_mix,
            seed=args.seed,
            num_envs=args.num_envs,
            action_repeat=args.repeat,
            decisions=model.num_timesteps,
            raw_frames=raw_frames,
            measured_raw_frames=raw_frames - warmup_frames,
            measured_decisions=rollout_size * len(durations),
            raw_frames_per_second=(raw_frames - warmup_frames) / durations.sum(),
            collected_frames_at_first_reward=first_reward_frame,
            rewarding_decisions=rewarding,
            episodes=episodes,
            wall_seconds=elapsed,
            decisions_per_second=rollout_size / durations.mean(),
            rollout_decisions_per_second=(rollout_size / durations).tolist(),
        )
        (args.output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report))
    finally:
        env.close()


if __name__ == "__main__":
    main()
