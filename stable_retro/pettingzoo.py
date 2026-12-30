"""Optional PettingZoo integration for simultaneous multiplayer games."""

from functools import partial

import numpy as np
from gymnasium import spaces
from gymnasium.utils.ezpickle import EzPickle
from pettingzoo import ParallelEnv, register

import stable_retro as retro


def _fit_frame(frame, shape):
    if frame.shape == shape:
        return frame
    if not frame.size:
        # The crop lies outside the current video mode.
        return np.zeros(shape, dtype=frame.dtype)
    height, width = frame.shape[:2]
    rows = np.arange(shape[0]) * height // shape[0]
    cols = np.arange(shape[1]) * width // shape[1]
    return frame[rows[:, None], cols]


class _RetroParallelEnv(ParallelEnv, EzPickle):
    """Expose each controller of a single RetroEnv as a PettingZoo agent.

    Experimental ``analog=True`` gives each agent its own buttons and sticks.
    """

    metadata = {**retro.RetroEnv.metadata, "name": "stable-retro/Retro-v0"}

    def __init__(
        self,
        game,
        *,
        players=2,
        max_cycles=None,
        obs_type=retro.Observations.IMAGE,
        render_mode=None,
        **kwargs,
    ):
        if (
            type(players) is not int
            or not 2 <= players <= retro.RetroEmulator.max_players
        ):
            raise ValueError(
                f"players must be an integer in 2..{retro.RetroEmulator.max_players}",
            )
        if max_cycles is not None and (type(max_cycles) is not int or max_cycles < 1):
            raise ValueError("max_cycles must be a positive integer or None")

        EzPickle.__init__(
            self,
            game,
            players=players,
            max_cycles=max_cycles,
            obs_type=obs_type,
            render_mode=render_mode,
            **kwargs,
        )
        self.possible_agents = [f"player_{i}" for i in range(players)]
        self.agents = []
        self.max_cycles = max_cycles
        self.render_mode = render_mode
        self._obs_type = obs_type
        self._cycles = 0
        self._make_env = partial(
            retro.make,
            game,
            players=players,
            obs_type=obs_type,
            render_mode=render_mode,
            **kwargs,
        )
        self._env = self._make_env()
        self._restart_from_power_on = False
        try:
            self.action_spaces = {
                agent: self._env._make_action_space(1) for agent in self.possible_agents
            }
            self.observation_spaces = {
                agent: self._player_observation_space(i)
                for i, agent in enumerate(self.possible_agents)
            }
        except Exception:
            self.close()
            raise

    def _player_observation_space(self, player):
        shape = self._env.observation_space.shape
        if self._obs_type == retro.Observations.IMAGE:
            width, height = self._env.em.get_resolution()
            x, y, crop_width, crop_height = self._env.data.crop_info(player)
            # A split-screen view may only become visible after a mode change.
            # Use the boot screen extent for an axis that starts offscreen.
            if x < width:
                width -= x
            if y < height:
                height -= y
            width = min(crop_width or width, width)
            height = min(crop_height or height, height)
            if self._env.em.get_rotation() % 2:
                height, width = width, height
            shape = (height, width, 3)
        return spaces.Box(0, 255, shape=shape, dtype=np.uint8)

    def _observations(self, agents, first_observation):
        if self._obs_type == retro.Observations.RAM:
            return {agent: first_observation.copy() for agent in agents}
        observations = {}
        for i, agent in enumerate(agents):
            frame = (
                first_observation
                if i == 0
                else self._env.get_screen(i, apply_rotation=True)
            )
            observations[agent] = _fit_frame(frame, self.observation_space(agent).shape)
        return observations

    def action_space(self, agent):
        return self.action_spaces[agent]

    def observation_space(self, agent):
        return self.observation_spaces[agent]

    def reset(self, seed=None, options=None):
        if self._restart_from_power_on:
            # A RetroEnv without a savestate keeps running on reset. Reopening
            # the game also works with cores that cannot serialize their state.
            self.close()
            self._env = self._make_env()
        self._restart_from_power_on = self._env.initial_state is None
        self._env.multi_rewards = True
        obs, info = self._env.reset(seed=seed, options=options)
        self._cycles = 0
        self.agents = self.possible_agents.copy()
        return self._observations(self.agents, obs), {
            agent: info.copy() for agent in self.agents
        }

    def _joint_action(self, actions):
        if actions.keys() != set(self.agents):
            raise ValueError("Provide exactly one action per active agent")
        for agent, action in actions.items():
            space = self.action_space(agent)
            if not space.contains(action):
                raise ValueError(f"Invalid action for {agent}: {action!r}")
            if isinstance(space, spaces.Dict):
                space, action = space["buttons"], action["buttons"]
            if isinstance(space, spaces.MultiDiscrete) and not np.issubdtype(
                np.asarray(action).dtype,
                np.integer,
            ):
                raise ValueError(f"Invalid action for {agent}: {action!r}")

        ordered = [actions[agent] for agent in self.agents]
        return self._combine_actions(self.action_space(self.agents[0]), ordered)

    @staticmethod
    def _combine_actions(space, actions):
        if isinstance(space, spaces.Dict):
            return {
                key: _RetroParallelEnv._combine_actions(
                    subspace,
                    [a[key] for a in actions],
                )
                for key, subspace in space.items()
            }
        if isinstance(space, spaces.Discrete):
            # RetroEnv decodes player 0 from the least significant digit.
            return sum(int(a) * int(space.n) ** i for i, a in enumerate(actions))
        return np.concatenate([np.asarray(a, dtype=space.dtype) for a in actions])

    def step(self, actions):
        if not self.agents:
            raise RuntimeError("Call reset() before stepping a new episode")
        agents = self.agents
        obs, rewards, terminated, truncated, info = self._env.step(
            self._joint_action(actions),
        )
        self._cycles += 1
        if (
            not terminated
            and self.max_cycles is not None
            and self._cycles >= self.max_cycles
        ):
            truncated = True
        if terminated or truncated:
            self.agents = []
        return (
            self._observations(agents, obs),
            dict(zip(agents, rewards, strict=True)),
            dict.fromkeys(agents, terminated),
            dict.fromkeys(agents, truncated),
            {agent: info.copy() for agent in agents},
        )

    def render(self):
        result = self._env.render()
        if self.render_mode == "human":
            return None
        return result

    def close(self):
        self.agents = []
        self._env.close()


register(
    "parallel",
    _RetroParallelEnv.metadata["name"],
    entry_point="stable_retro.pettingzoo:_RetroParallelEnv",
)
