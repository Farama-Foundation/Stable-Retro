![Stable-retro gif](_static/img/retro_games.png)

**Stable-Retro is a maintained fork of OpenAI’s Retro library.**

stable-retro lets you turn classic video games into Gymnasium environments for reinforcement learning. Supported plateforms includes Sega Master System/Genesis/CD/32X/Saturn/Dreamcast, NES, SNES, Nintendo 64/DS, Atari 2600, Arcade Machines and more

- [Supported emulators](supported_emulators.md)
- [Supported games](supported_games.md)

See [Getting Started](getting_started.md) for instructions on running this PPO example with the bundled Airstriker ROM.

```python
"""
Train, save and evaluate a PPO agent with Stable-Baselines3.
"""

import argparse
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

import gymnasium as gym
import numpy as np
from gymnasium.wrappers import TimeLimit

import stable_retro as retro

FRAME_SKIP = 4


class StochasticFrameSkip(gym.Wrapper):
    def __init__(self, env, n, stickprob):
        gym.Wrapper.__init__(self, env)
        self.n = n
        self.stickprob = stickprob
        self.curac = None
        self.rng = np.random.RandomState()
        self.supports_want_render = hasattr(env, "supports_want_render")

    def reset(self, **kwargs):
        self.curac = None
        return self.env.reset(**kwargs)

    def step(self, ac):
        terminated = False
        truncated = False
        totrew = 0
        for i in range(self.n):
            # First step after reset, use action
            if self.curac is None:
                self.curac = ac
            # First substep, delay with probability=stickprob
            elif i == 0:
                if self.rng.rand() > self.stickprob:
                    self.curac = ac
            # Second substep, new action definitely kicks in
            elif i == 1:
                self.curac = ac
            if self.supports_want_render and i < self.n - 1:
                ob, rew, terminated, truncated, info = self.env.step(
                    self.curac,
                    want_render=False,
                )
            else:
                ob, rew, terminated, truncated, info = self.env.step(self.curac)
            totrew += rew
            if terminated or truncated:
                break
        return ob, totrew, terminated, truncated, info


def make_retro(*, game, state=None, max_episode_steps=4500, **kwargs):
    if state is None:
        state = retro.State.DEFAULT
    env = retro.make(game, state, **kwargs)
    env = StochasticFrameSkip(env, n=FRAME_SKIP, stickprob=0.25)
    if max_episode_steps is not None:
        env = TimeLimit(env, max_episode_steps=max_episode_steps)
    return env


def wrap_deepmind_retro(env):
    """
    Configure environment for retro games, using config similar to DeepMind-style Atari in openai/baseline's wrap_deepmind
    """
    from stable_baselines3.common.atari_wrappers import ClipRewardEnv, WarpFrame

    env = WarpFrame(env)
    env = ClipRewardEnv(env)
    return env


def positive_int(value):
    value = int(value)
    if value < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return value


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--game", default="Airstriker-Genesis-v0", help="game ID")
    parser.add_argument(
        "--state",
        default=retro.State.DEFAULT,
        help="initial save state",
    )
    parser.add_argument(
        "--scenario",
        default=None,
        help="reward and termination scenario",
    )
    parser.add_argument(
        "--num-envs",
        type=positive_int,
        default=8,
        help="number of parallel environments",
    )
    parser.add_argument(
        "--timesteps",
        type=positive_int,
        default=100_000_000,
        help="total training steps across all environments, rounded up to a full rollout",
    )
    parser.add_argument(
        "--save-path",
        type=Path,
        help="model output path (omit for a timestamped ZIP in the current directory)",
    )
    parser.add_argument(
        "--eval-episodes",
        type=positive_int,
        default=5,
        help="number of episodes to evaluate after training",
    )
    parser.add_argument(
        "--play",
        action="store_true",
        help="watch one episode after evaluation (requires a display)",
    )
    args = parser.parse_args(argv)
    if args.save_path is not None:
        if not args.save_path.suffix and not args.save_path.is_dir():
            args.save_path = args.save_path.with_suffix(".zip")
        if args.save_path.is_dir():
            parser.error(
                f"--save-path must include a filename ({args.save_path} is a directory)",
            )
    return args


def play_episode(model, env):
    """Show the full-color game at its original speed, with one action per frame skip."""
    from stable_retro.rendering import SimpleImageViewer

    step_duration = FRAME_SKIP / env.get_attr("metadata")[0]["video.frames_per_second"]
    with closing(SimpleImageViewer()) as viewer:
        obs = env.reset()
        while True:
            start = time.perf_counter()
            viewer.imshow(env.render())
            if not viewer.isopen:
                break
            action, _ = model.predict(obs, deterministic=True)
            obs, _, done, _ = env.step(action)
            if done[0]:
                break
            time.sleep(max(0, step_duration - (time.perf_counter() - start)))


def main():
    args = parse_args()

    from stable_baselines3 import PPO
    from stable_baselines3.common.evaluation import evaluate_policy
    from stable_baselines3.common.monitor import Monitor
    from stable_baselines3.common.vec_env import (
        DummyVecEnv,
        SubprocVecEnv,
        VecFrameStack,
        VecTransposeImage,
    )

    def make_env():
        env = make_retro(
            game=args.game,
            state=args.state,
            scenario=args.scenario,
            render_mode="rgb_array",
        )
        # Record the original episode return before clipping rewards for PPO.
        return wrap_deepmind_retro(Monitor(env))

    def stack_frames(venv):
        return VecTransposeImage(VecFrameStack(venv, n_stack=4))

    n_steps = 128
    rollout_fraction = n_steps * args.num_envs / args.timesteps

    def learning_rate(progress_remaining):
        # SB3 reports progress after collecting a rollout. Decay from its start
        # so even a single rollout trains at the initial learning rate.
        remaining_at_start = progress_remaining + rollout_fraction
        return 2.5e-4 * min(1.0, max(0.0, remaining_at_start))

    with closing(SubprocVecEnv([make_env] * args.num_envs)) as workers:
        model = PPO(
            policy="CnnPolicy",
            env=stack_frames(workers),
            learning_rate=learning_rate,
            n_steps=n_steps,
            batch_size=32,
            n_epochs=4,
            gamma=0.99,
            gae_lambda=0.95,
            clip_range=0.1,
            ent_coef=0.01,
            verbose=1,
        )
        model.learn(total_timesteps=args.timesteps, log_interval=1)

    path = args.save_path or Path(f"ppo-{args.game}-{datetime.now():%Y%m%d-%H%M%S}.zip")
    model.save(path)
    print(f"Saved model to {path}", flush=True)

    with closing(DummyVecEnv([make_env])) as single_env:
        env = stack_frames(single_env)
        mean, std = evaluate_policy(
            model,
            env,
            n_eval_episodes=args.eval_episodes,
            deterministic=True,
        )
        print(
            f"Evaluation results for {args.eval_episodes} "
            f"{'episode' if args.eval_episodes == 1 else 'episodes'}\n"
            f"Mean return = {mean:.2f}, standard deviation = {std:.2f}",
        )
        if args.play:
            print("Playing one episode. Close the window to stop playback.")
            play_episode(model, env)


if __name__ == "__main__":
    main()
```
