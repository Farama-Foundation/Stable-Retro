"""Evaluate a Pong benchmark checkpoint on Stella and replay one match on CUDA."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from stable_baselines3 import PPO
from stable_baselines3.common.vec_env import VecFrameStack, VecTransposeImage

from scripts.benchmark_pong_ppo import LIMIT, PaddleControls, pong_batch
from scripts.benchmark_sonic_ppo import weight_digest


def wrap(base):
    return VecTransposeImage(
        VecFrameStack(PaddleControls(base), 4, channels_order="last"),
    )


def update_digest(digest, obs, reward, done, info):
    image = info["terminal_observation"] if done else obs
    digest.update(np.ascontiguousarray(image))
    digest.update(np.asarray([reward], dtype="<f4"))
    digest.update(bytes([int(done), int(info["TimeLimit.truncated"])]))
    digest.update(
        np.asarray(
            [
                info[key]
                for key in ("score1", "score2", "ball_x", "ball_y", "p1_pos", "p2_pos")
            ],
            dtype="<i8",
        ),
    )


def evaluate(directory, samples, first_seed, verify_cuda):
    report = json.loads((directory / "result.json").read_text())
    frame_skip = report.get("frame_skip", 1)
    seeds = list(range(first_seed, first_seed + samples))
    trials = [
        (name, seed)
        for name in ("random", "untrained_stochastic", "trained_stochastic")
        for seed in seeds
    ]
    trials.extend(
        [
            ("untrained_deterministic", first_seed),
            ("trained_deterministic", first_seed),
        ],
    )
    target = trials.index(("trained_stochastic", first_seed))
    generators = [np.random.default_rng(seed) for name, seed in trials]
    scores = [None] * len(trials)
    first_points = [None] * len(trials)
    trace = []
    digest = hashlib.sha256()
    env = wrap(pong_batch("cpu", len(trials), frame_skip))
    raw_frames = np.zeros(len(trials), np.int64)
    try:
        # Use the training thread count for the orthogonal weight initialization.
        torch.set_num_threads(4)
        trained = PPO.load(directory / "policy.zip", device="cpu")
        # SB3 initializes the convolutional policy on the host before moving
        # it to the training device. Verify the starting weights explicitly.
        initial = PPO(
            "CnnPolicy",
            env,
            seed=report["seed"],
            device="cpu",
            n_steps=8,
            batch_size=8,
        )
        if (
            weight_digest(initial.policy) != report["initial_weights_sha256"]
            or weight_digest(trained.policy) != report["final_weights_sha256"]
        ):
            raise RuntimeError("Evaluation policy weights differ from the benchmark")
        torch.set_num_threads(1)
        models = {"untrained": initial.policy, "trained": trained.policy}
        observation = env.reset()
        digest.update(np.ascontiguousarray(observation[target]))
        for decision in range(1, LIMIT + 1):
            actions = np.zeros(len(trials), np.int64)
            for i, (kind, _) in enumerate(trials):
                if kind == "random" and scores[i] is None:
                    actions[i] = generators[i].integers(3)
            for name, policy in models.items():
                indices = [
                    i
                    for i, (kind, _) in enumerate(trials)
                    if kind.startswith(name + "_") and scores[i] is None
                ]
                if indices:
                    with torch.inference_mode():
                        tensor, _ = policy.obs_to_tensor(observation[indices])
                        probabilities = policy.get_distribution(
                            tensor,
                        ).distribution.probs.numpy()
                    for i, distribution in zip(indices, probabilities):
                        actions[i] = (
                            np.argmax(distribution)
                            if trials[i][0].endswith("_deterministic")
                            else generators[i].choice(len(distribution), p=distribution)
                        )
            observation, rewards, dones, infos = env.step(actions)
            raw_frames += [info.get("raw_frames", 1) for info in infos]
            for i in np.flatnonzero(rewards > 0):
                if scores[i] is None and first_points[i] is None:
                    first_points[i] = int(raw_frames[i])
            if scores[target] is None:
                trace.append(int(actions[target]))
                update_digest(
                    digest,
                    observation[target],
                    rewards[target],
                    dones[target],
                    infos[target],
                )
            for i in np.flatnonzero(dones):
                if scores[i] is None:
                    info = infos[i]
                    scores[i] = dict(
                        policy=trials[i][0],
                        seed=trials[i][1],
                        first_point_frame=first_points[i],
                        decisions=decision,
                        frames=int(raw_frames[i]),
                        score1=int(info["score1"]),
                        score2=int(info["score2"]),
                        truncated=bool(info["TimeLimit.truncated"]),
                    )
            if all(score is not None for score in scores):
                break
        if any(score is None for score in scores):
            raise RuntimeError("Evaluation did not reach the episode boundary")
    finally:
        env.close()
    if verify_cuda:
        env = wrap(pong_batch("cuda", 1, frame_skip))
        actual = hashlib.sha256()
        try:
            actual.update(np.ascontiguousarray(env.reset()[0]))
            for action in trace:
                observation, rewards, dones, infos = env.step([action])
                update_digest(actual, observation[0], rewards[0], dones[0], infos[0])
            if actual.digest() != digest.digest():
                raise RuntimeError("Trained-action playback differs on CUDA")
        finally:
            env.close()
    result = dict(
        episodes=scores,
        frame_skip=frame_skip,
        replay_decisions=len(trace),
        replay_frames=scores[target]["frames"],
        replay_sha256=digest.hexdigest(),
        cuda_verified=verify_cuda,
    )
    (directory / "evaluation.json").write_text(json.dumps(result, indent=2) + "\n")
    np.save(directory / "evaluation_actions.npy", np.asarray(trace, dtype=np.uint8))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory",
        type=Path,
        help="Output directory from benchmark_pong_ppo",
    )
    parser.add_argument(
        "--samples",
        type=int,
        default=8,
        help="Independent action-sampling seeds per stochastic policy",
    )
    parser.add_argument("--seed", type=int, default=1190)
    parser.add_argument("--verify-cuda", action="store_true")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("samples must be positive")
    print(
        json.dumps(
            evaluate(args.directory, args.samples, args.seed, args.verify_cuda),
            indent=2,
        ),
    )
