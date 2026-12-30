"""Evaluate Battle Bull policies on stock CPU Gambatte from the training start state."""

import argparse
import hashlib
import json
from functools import partial
from pathlib import Path

import numpy as np
import torch
from stable_baselines3 import PPO
from stable_baselines3.common.vec_env import (
    SubprocVecEnv,
    VecFrameStack,
    VecTransposeImage,
)

from scripts.benchmark_battlebull_ppo import BattleBullVecEnv, cpu_game
from scripts.benchmark_sonic_ppo import weight_digest


def record_step(digest, obs, reward, done, info):
    digest.update(np.ascontiguousarray(obs))
    if done:
        digest.update(np.ascontiguousarray(info["terminal_observation"]))
    digest.update(np.asarray(reward, dtype="<f4"))
    digest.update(bytes([int(done), int(info["TimeLimit.truncated"])]))
    digest.update(
        np.asarray(
            [
                info[key]
                for key in ("score", "lives", "enemies_remaining", "raw_frames")
            ],
            dtype="<i8",
        ),
    )


def evaluate(directory, samples, first_seed, verify_cuda=False):
    report = json.loads((directory / "result.json").read_text())
    trials = [
        (name, seed)
        for name in ("random", "untrained", "trained")
        for seed in range(first_seed, first_seed + samples)
    ]
    rngs = [np.random.default_rng(seed) for _, seed in trials]
    target = trials.index(("trained", first_seed))
    actions_played = []
    digest = hashlib.sha256()
    env = SubprocVecEnv(
        [partial(cpu_game, report["action_repeat"])] * len(trials),
        start_method="fork",
    )
    env = VecTransposeImage(VecFrameStack(env, 4, channels_order="last"))
    try:
        torch.set_num_threads(2)
        trained = PPO.load(directory / "policy.zip", device="cpu").policy
        initial = PPO(
            "CnnPolicy",
            env,
            seed=report["seed"],
            device="cpu",
            n_steps=8,
            batch_size=8,
        ).policy
        if (
            "initial_weights_sha256" in report
            and weight_digest(initial) != report["initial_weights_sha256"]
        ):
            raise ValueError("Evaluation starting weights differ from training")
        if (
            "final_weights_sha256" in report
            and weight_digest(trained) != report["final_weights_sha256"]
        ):
            raise ValueError("Evaluation checkpoint differs from training")
        torch.set_num_threads(1)
        observations = env.reset()
        digest.update(np.ascontiguousarray(observations[target]))
        results = [None] * len(trials)
        returns = np.zeros(len(trials))
        lengths = np.zeros(len(trials), dtype=np.int64)
        first_scores = [None] * len(trials)
        enemies = np.full(len(trials), 255, dtype=np.int64)
        for _ in range(10000):
            actions = np.zeros((len(trials), 3), np.int64)
            for i in range(samples):
                actions[i] = rngs[i].integers([5, 2, 2])
            with torch.inference_mode():
                for name, policy in (("untrained", initial), ("trained", trained)):
                    indices = [
                        i
                        for i, (kind, _) in enumerate(trials)
                        if kind == name and results[i] is None
                    ]
                    if not indices:
                        continue
                    tensor, _ = policy.obs_to_tensor(observations[indices])
                    heads = policy.get_distribution(tensor).distribution
                    for j, head in enumerate(heads):
                        for i, probabilities in zip(indices, head.probs.numpy()):
                            actions[i, j] = rngs[i].choice(
                                len(probabilities),
                                p=probabilities,
                            )
            observations, rewards, dones, infos = env.step(actions)
            if results[target] is None:
                actions_played.append(actions[target].copy())
                record_step(
                    digest,
                    observations[target],
                    rewards[target],
                    dones[target],
                    infos[target],
                )
            for i, info in enumerate(infos):
                if results[i] is not None:
                    continue
                returns[i] += rewards[i]
                lengths[i] += info["raw_frames"]
                enemies[i] = min(enemies[i], info["enemies_remaining"])
                if rewards[i] > 0 and first_scores[i] is None:
                    first_scores[i] = int(lengths[i])
                if dones[i]:
                    results[i] = dict(
                        policy=trials[i][0],
                        seed=trials[i][1],
                        raw_return=float(returns[i]),
                        score=info["score"],
                        minimum_enemies=int(enemies[i]),
                        frames=int(lengths[i]),
                        first_reward_frame=first_scores[i],
                        truncated=info["TimeLimit.truncated"],
                    )
            if all(result is not None for result in results):
                break
        if any(result is None for result in results):
            raise RuntimeError("Evaluation did not reach the episode boundary")
    finally:
        env.close()
    if verify_cuda:
        env = VecTransposeImage(
            VecFrameStack(
                BattleBullVecEnv(1, report["action_repeat"]),
                4,
                channels_order="last",
            ),
        )
        try:
            replay = hashlib.sha256(np.ascontiguousarray(env.reset()[0]))
            for action in actions_played:
                obs, rewards, dones, infos = env.step(action[None])
                record_step(replay, obs[0], rewards[0], dones[0], infos[0])
            if replay.digest() != digest.digest():
                raise ValueError("CUDA replay differs from the CPU policy evaluation")
        finally:
            env.close()
    output = dict(
        emulator="cpu",
        action_repeat=report["action_repeat"],
        episodes=results,
        replay_seed=first_seed,
        replay_decisions=len(actions_played),
        replay_sha256=digest.hexdigest(),
        cuda_verified=verify_cuda,
    )
    (directory / "evaluation.json").write_text(json.dumps(output, indent=2) + "\n")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--samples", type=int, default=8)
    parser.add_argument("--seed", type=int, default=1000)
    parser.add_argument("--verify-cuda", action="store_true")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("samples must be positive")
    print(
        json.dumps(evaluate(args.directory, args.samples, args.seed, args.verify_cuda)),
    )
