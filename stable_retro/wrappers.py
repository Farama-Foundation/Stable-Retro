"""Gymnasium action wrappers for Stable Retro."""

import gymnasium as gym
import numpy as np


class FlatAnalogActions(gym.ActionWrapper):
    """Experimental flat Box for policies that cannot output Dict actions.

    Wrap a RetroEnv created with analog=True and Actions.FILTERED or Actions.ALL.
    Positive button values press a button. All stick axes remain continuous.
    Verify the mapping in your game before training.
    """

    def __init__(self, env):
        super().__init__(env)
        space = env.action_space
        if not isinstance(space, gym.spaces.Dict) or not isinstance(
            space["buttons"],
            gym.spaces.MultiBinary,
        ):
            raise ValueError(
                "FlatAnalogActions requires analog=True and Actions.FILTERED or Actions.ALL",
            )
        self._buttons = space["buttons"].n
        self._stick_shape = space["sticks"].shape
        size = self._buttons + 2 * self._stick_shape[0]
        self.action_space = gym.spaces.Box(-1, 1, (size,), np.float32)

    def action(self, action):
        """Decode all players' buttons followed by all players' stick pairs."""
        if not self.action_space.contains(action):
            raise ValueError(f"Expected a flat analog action in {self.action_space}")
        values = np.asarray(action, dtype=np.float32)
        return {
            "buttons": (values[: self._buttons] > 0).astype(np.int8),
            "sticks": values[self._buttons :].reshape(self._stick_shape),
        }

    def advance_frames(self, count=1, action=None):
        """Hold a flat action or release all inputs during frame advance."""
        decoded = None if action is None else self.action(action)
        return self.env.advance_frames(count, decoded)
