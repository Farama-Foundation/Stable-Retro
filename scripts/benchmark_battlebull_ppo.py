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
from stable_retro.gpu.sb3 import GpuVecEnv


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


class BattleBullVecEnv(GpuVecEnv):
    """Freeze a finished lane until the repeated action ends for its neighbors."""

    def __init__(self, count, repeat):
        batch = retro.make_vec(
            GAME,
            count,
            obs_type=retro.Observations.IMAGE,
            image_format="gray84",
        )
        super().__init__(batch, max_episode_steps=10000)
        self.action_space = gym.spaces.MultiDiscrete([5, 2, 2])
        self.repeat = repeat

    def step_wait(self):
        controls = self._take_actions()
        direction, b, a = controls.T
        buttons = np.zeros((self.num_envs, 9), dtype=np.uint8)
        moving = np.flatnonzero(direction)
        buttons[moving, 3 + direction[moving]] = 1
        buttons[:, 0], buttons[:, 8] = b, a
        masks = self.batch.encode_actions(buttons)
        active = np.ones(self.num_envs, dtype=bool)
        total = np.zeros(self.num_envs, dtype=np.float32)
        infos = [{} for _ in range(self.num_envs)]
        for frame in range(1, self.repeat + 1):
            self.batch._native.step(masks, active.astype(np.uint8))
            self.batch._check_faults()
            self.batch._scenario.evaluate(self.batch._native.ram_device())
            result = self.batch._scenario.results()
            total[active] += result["rewards"][active]
            self._elapsed[active] += 1
            terminated = result["dones"].astype(bool)
            ended = active & (terminated | (self._elapsed >= self.max_episode_steps))
            capture = active if frame == self.repeat else ended
            for i in np.flatnonzero(capture):
                infos[i] = dict(
                    zip(self.batch.program.names, map(int, result["values"][i])),
                )
                infos[i].update(
                    raw_frames=frame,
                    **{"TimeLimit.truncated": bool(ended[i] and not terminated[i])},
                )
            active &= ~ended
            if not active.any():
                break
        obs = self.batch._observation()
        for i in np.flatnonzero(~active):
            infos[i]["terminal_observation"] = obs[i].copy()
        self._reset_done(obs, ~active)
        return obs, total, ~active, infos


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("emulator", choices=("cpu", "cuda"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--num-envs", type=int, default=8)
    parser.add_argument("--rollouts", type=int, default=12)
    parser.add_argument("--repeat", type=int, default=12)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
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
        env = BattleBullVecEnv(args.num_envs, args.repeat)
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
            policy_device="cuda",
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
