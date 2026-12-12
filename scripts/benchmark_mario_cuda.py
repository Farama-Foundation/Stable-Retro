"""Benchmark native Mario CUDA stepping or a full SB3 CNN PPO rollout and update."""

import argparse
import hashlib
import json
import time

import numpy as np

import stable_retro as retro


def benchmark_native(batch):
    # Packed NES controller bytes in the order used by the reference trace.
    actions = np.array([0, 128, 129, 130, 131, 64, 65, 2], dtype=np.uint8)
    trace = np.random.default_rng(300).choice(actions, (128, batch.num_envs))
    batch.reset()
    native = batch._native
    for frame in trace[:64]:
        native.step(frame)
    start = time.perf_counter()
    for frame in trace[64:]:
        native.step(frame)
    seconds = time.perf_counter() - start
    if native.faults().any():
        raise RuntimeError("NES emulation fault during benchmark")
    frames = 64 * batch.num_envs
    return {
        "timed_frames": frames,
        "frames_per_second": frames / seconds,
        "final_ram_sha256": hashlib.sha256(native.ram().tobytes()).hexdigest(),
    }


def benchmark_ppo(batch):
    import gymnasium as gym
    import torch
    from stable_baselines3.common.vec_env import (
        VecEnvWrapper,
        VecFrameStack,
        VecTransposeImage,
    )

    from scripts.benchmark_sonic_ppo import TimedPPO, weight_digest
    from stable_retro.gpu.sb3 import GpuVecEnv

    class MarioControls(VecEnvWrapper):
        def reset(self):
            return self.venv.reset()

        def step_async(self, actions):
            buttons = np.zeros((self.num_envs, batch.num_buttons), dtype=np.uint8)
            buttons[:, batch.buttons.index("UP")] = actions[:, 0] == 1
            buttons[:, batch.buttons.index("DOWN")] = actions[:, 0] == 2
            buttons[:, batch.buttons.index("LEFT")] = actions[:, 1] == 1
            buttons[:, batch.buttons.index("RIGHT")] = actions[:, 1] == 2
            buttons[:, batch.buttons.index("A")] = actions[:, 2]
            buttons[:, batch.buttons.index("B")] = actions[:, 3]
            self.venv.step_async(buttons)

        def step_wait(self):
            observations, rewards, dones, infos = self.venv.step_wait()
            return observations, np.sign(rewards), dones, infos

    class PhaseTimedPPO(TimedPPO):
        def train(self):
            torch.cuda.synchronize()
            self.collection_ends.append(time.perf_counter())
            super().train()

    torch.set_num_threads(4)
    controls = MarioControls(
        GpuVecEnv(batch, max_episode_steps=4500),
        action_space=gym.spaces.MultiDiscrete([3, 3, 2, 2]),
    )
    env = VecTransposeImage(VecFrameStack(controls, 4, channels_order="last"))
    rollout_steps = 128
    model = PhaseTimedPPO(
        "CnnPolicy",
        env,
        device="cuda",
        seed=42,
        n_steps=rollout_steps,
        batch_size=256,
        n_epochs=4,
        learning_rate=2.5e-4,
        gamma=0.99,
        gae_lambda=0.95,
        clip_range=0.1,
        ent_coef=0.01,
    )
    model.collection_ends = []
    model.update_ends = []
    rollout_size = batch.num_envs * rollout_steps
    model.learn(total_timesteps=3 * rollout_size)
    # The first update is warm-up. Time both subsequent collection/update cycles.
    updates = np.asarray(model.update_ends)
    collections = np.asarray(model.collection_ends)
    decisions = 2 * rollout_size
    return {
        "timed_decisions": decisions,
        "decisions_per_second": decisions / (updates[-1] - updates[0]),
        "collection_seconds": (collections[1:] - updates[:-1]).tolist(),
        "optimizer_seconds": (updates[1:] - collections[1:]).tolist(),
        "final_weights_sha256": weight_digest(model.policy),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["native", "ppo"])
    parser.add_argument("num_envs", type=int)
    parser.add_argument(
        "--execution-width",
        type=int,
        help="CUDA threads per interpreter block (default: use the backend heuristic)",
    )
    args = parser.parse_args()
    image = {"obs_type": retro.Observations.IMAGE, "image_format": "gray84"}
    with retro.make_vec(
        "SuperMarioBros-Nes-v0",
        args.num_envs,
        backend="cuda",
        state="Level1-1",
        **(image if args.mode == "ppo" else {}),
    ) as batch:
        if args.execution_width is not None:
            batch._native.set_execution_width(args.execution_width)
        result = benchmark_ppo(batch) if args.mode == "ppo" else benchmark_native(batch)
    print(json.dumps({**vars(args), **result}, indent=2))


if __name__ == "__main__":
    main()
