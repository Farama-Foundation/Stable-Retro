import gc
import gzip
import json
import os
import warnings

import gymnasium as gym
import numpy as np
from gymnasium.utils.ezpickle import EzPickle

import stable_retro as retro
import stable_retro.data

__all__ = ["RetroEnv"]


class _AnalogBox(gym.spaces.Box):
    """Check list inputs before Gymnasium rounds them to float32."""

    def contains(self, x):
        try:
            values = np.asarray(x)
        except (ValueError, TypeError, OverflowError):
            return False
        if isinstance(x, np.ndarray):
            return super().contains(values)
        return bool(
            values.dtype.kind in "iuf"
            and values.shape == self.shape
            and np.all(values >= self.low)
            and np.all(values <= self.high),
        )


class RetroEnv(gym.Env, EzPickle):
    """
    Gym Retro environment class

    Provides a Gym interface to classic video games.

    The experimental ``analog=True`` option adds normalized stick axes on
    N64 and Dreamcast using the standard joypad. Only Actions.ALL exposes
    N64's right stick, which can trigger C-buttons. Verify the controls in
    your game before training, especially the Dreamcast button labels.
    BK2 recording is unavailable with analog input.
    """

    metadata = {"render_modes": ["human", "rgb_array"], "video.frames_per_second": 60.0}

    def __init__(
        self,
        game,
        state=retro.State.DEFAULT,
        scenario=None,
        info=None,
        use_restricted_actions=retro.Actions.FILTERED,
        record=False,
        players=1,
        inttype=retro.data.Integrations.STABLE,
        obs_type=retro.Observations.IMAGE,
        render_mode="human",
        controller_devices=None,
        *,
        analog=False,
    ):
        """Initialize a Retro environment for a specific game/state configuration."""
        if not isinstance(analog, bool):
            raise ValueError("analog must be a boolean")
        if (
            isinstance(players, bool)
            or not isinstance(players, int)
            or not 1 <= players <= retro.RetroEmulator.max_players
        ):
            raise ValueError("players must be an integer in 1..4")
        if inttype is retro.data.Integrations.DEFAULT or isinstance(
            inttype,
            retro.data.DefaultIntegrations,
        ):
            retro.data.DefaultIntegrations._init()
            inttype = retro.data.DefaultIntegrations.DEFAULT

        EzPickle.__init__(
            self,
            game,
            state,
            scenario,
            info,
            use_restricted_actions,
            record,
            players,
            inttype,
            obs_type,
            render_mode,
            controller_devices,
            analog=analog,
        )
        if not hasattr(self, "spec"):
            self.spec = None
        self._obs_type = obs_type
        self.img = None
        self.ram = None
        self.viewer = None
        self.movie = None
        self._movie_pending = False
        self.movie_id = 0
        self.gamename = game
        self.statename = state
        self.initial_state = None
        self.players = players

        # Don't return multiple rewards in multiplayer mode by default
        # as stable-baselines3 vectorized environments doesn't support it
        self.multi_rewards = False

        metadata = {}
        rom_path = retro.data.get_original_romfile_path(game, inttype)
        metadata_path = retro.data.get_file_path(game, "metadata.json", inttype)

        if state == retro.State.NONE:
            self.statename = None
        elif state == retro.State.DEFAULT:
            self.statename = None
            try:
                with open(metadata_path) as f:
                    metadata = json.load(f)
                if "default_player_state" in metadata and self.players <= len(
                    metadata["default_player_state"],
                ):
                    self.statename = metadata["default_player_state"][self.players - 1]
                elif "default_state" in metadata:
                    self.statename = metadata["default_state"]
                else:
                    self.statename = None
            except (OSError, json.JSONDecodeError):
                pass

        if self.statename:
            self.load_state(self.statename, inttype)

        self.data = retro.data.GameData()

        if info is None:
            info = "data"

        if info.endswith(".json"):
            # assume it's a path
            info_path = info
        else:
            info_path = retro.data.get_file_path(game, info + ".json", inttype)

        if scenario is None:
            scenario = "scenario"

        if scenario.endswith(".json"):
            # assume it's a path
            scenario_path = scenario
        else:
            scenario_path = retro.data.get_file_path(game, scenario + ".json", inttype)

        self.system = retro.get_romfile_system(rom_path)
        core = retro.get_system_info(self.system)
        self.num_sticks = core.get("analog_sticks", 0) if analog else 0
        if analog:
            # Parallel N64 maps the right stick to C-buttons after action filtering.
            if use_restricted_actions != retro.Actions.ALL:
                self.num_sticks = core.get("restricted_analog_sticks", self.num_sticks)
            if not self.num_sticks:
                raise ValueError(f"Analog sticks are unavailable for {self.system}")
            message = (
                "Analog stick support is experimental. Verify the controls in your "
                "game before training. BK2 recording is unavailable."
            )
            if self.system == "Dreamcast":
                message += (
                    " Dreamcast button labels differ from Flycast's standard "
                    "controller mapping. See the controller guide for the index table."
                )
            warnings.warn(message, stacklevel=2)

        self.movie_path = None
        if record is True:
            self.auto_record()
        elif record is not False:
            self.auto_record(record)

        # We can't have more than one emulator per process. Before creating an
        # emulator, ensure that unused ones are garbage-collected
        gc.collect()
        self.em = retro.RetroEmulator(
            rom_path,
            players=players,
            analog_sticks=self.num_sticks,
        )
        try:
            for port, device in (controller_devices or {}).items():
                self.em.set_controller_port_device(port, device)
        except Exception:
            del self.em
            raise
        self.em.configure_data(self.data)
        self.em.step()

        self.buttons = core["buttons"]
        self.num_buttons = len(self.buttons)

        try:
            assert self.data.load(
                info_path,
                scenario_path,
            ), "Failed to load info ({}) or scenario ({})".format(
                info_path,
                scenario_path,
            )
        except Exception:
            del self.em
            raise

        self.button_combos = self.data.valid_actions()
        self.use_restricted_actions = use_restricted_actions
        self.action_space = self._make_action_space(players)

        if self._obs_type == retro.Observations.RAM:
            shape = self.get_ram().shape
        else:
            img = [self.get_screen(p, apply_rotation=True) for p in range(players)]
            shape = img[0].shape
        self.observation_space = gym.spaces.Box(
            low=0,
            high=255,
            shape=shape,
            dtype=np.uint8,
        )

        self.render_mode = render_mode

    def _make_action_space(self, players):
        if self.use_restricted_actions == retro.Actions.DISCRETE:
            combos = 1
            for combo in self.button_combos:
                combos *= len(combo)
            buttons = gym.spaces.Discrete(combos**players)
        elif self.use_restricted_actions == retro.Actions.MULTI_DISCRETE:
            buttons = gym.spaces.MultiDiscrete(
                [len(combos) for combos in self.button_combos] * players,
            )
        else:
            buttons = gym.spaces.MultiBinary(self.num_buttons * players)
        if not self.num_sticks:
            return buttons
        return gym.spaces.Dict(
            buttons=buttons,
            sticks=_AnalogBox(-1, 1, (players * self.num_sticks, 2), np.float32),
        )

    def _update_obs(self):
        if self._obs_type == retro.Observations.RAM:
            self.ram = self.get_ram()
            return self.ram
        elif self._obs_type == retro.Observations.IMAGE:
            self.img = self.get_screen(apply_rotation=True)
            return self.img
        else:
            raise ValueError(f"Unrecognized observation type: {self._obs_type}")

    def _rotation_steps(self):
        try:
            rotation = int(self.em.get_rotation())
        except AttributeError:
            return 0
        return rotation % 4

    def _apply_rotation(self, image):
        steps = self._rotation_steps()
        if steps == 0:
            return image
        if steps == 1:
            return np.flipud(np.swapaxes(image, 0, 1))
        if steps == 2:
            return np.flipud(np.fliplr(image))
        if steps == 3:
            return np.fliplr(np.swapaxes(image, 0, 1))
        return image

    def action_to_array(self, a):
        """Return the per-player digital button masks, excluding stick axes."""
        if self.num_sticks:
            if not self.action_space.contains(a):
                raise ValueError(f"Expected an analog action in {self.action_space}")
            a = a["buttons"]
        actions = []
        for p in range(self.players):
            action = 0
            if self.use_restricted_actions == retro.Actions.DISCRETE:
                for combo in self.button_combos:
                    a, current = divmod(a, len(combo))
                    action |= combo[current]
            elif self.use_restricted_actions == retro.Actions.MULTI_DISCRETE:
                num_combos = len(self.button_combos)
                ap = a[num_combos * p : num_combos * (p + 1)]
                for i in range(len(ap)):
                    buttons = self.button_combos[i]
                    action |= buttons[ap[i]]
            else:
                ap = a[self.num_buttons * p : self.num_buttons * (p + 1)]
                for i in range(len(ap)):
                    action |= int(ap[i]) << i
                if self.use_restricted_actions == retro.Actions.FILTERED:
                    action = self.data.filter_action(action)
            ap = np.zeros([self.num_buttons], np.uint8)
            for i in range(self.num_buttons):
                ap[i] = (action >> i) & 1
            actions.append(ap)
        return actions

    def _set_sticks(self, sticks=None):
        # Like a button mask, each stick holds its value until the next update.
        for i in range(self.players * self.num_sticks):
            player, stick = divmod(i, self.num_sticks)
            x, y = (0, 0) if sticks is None else sticks[i]
            self.em.set_analog_stick(x, y, stick, player)

    def _prepare_action(self, action):
        buttons = self.action_to_array(action)
        if self.num_sticks:
            # Convert every row before updating any player. Use the same
            # precision for lists, arrays and PettingZoo joint actions.
            self._set_sticks(np.asarray(action["sticks"], dtype=np.float32))
        return buttons

    def _start_movie(self, *, reset):
        # The first input can come from reset() or from an already running game.
        state = self.initial_state if reset else None
        self.movie.set_state(state or self.em.get_state(), starts_with_reset=reset)
        self._movie_pending = False

    def _step_emulator(self, buttons, *, frame_advance=False):
        if self._movie_pending:
            self._start_movie(reset=False)
        for p, ap in enumerate(buttons):
            if self.movie:
                for i in range(self.num_buttons):
                    self.movie.set_key(i, ap[i], p)
            self.em.set_button_mask(ap, p)

        if self.movie:
            self.movie.step(frame_advance=frame_advance)
        self.em.step()

    def advance_frames(self, count=1, action=None):
        """Emulate count frames with a held action and return the final observation.

        Omit action to release all buttons and center the sticks. Scenario
        evaluation pauses during the advance, and the last frame becomes the
        baseline for RAM deltas.
        """
        if self.img is None and self.ram is None:
            raise RuntimeError("Please call env.reset() before env.advance_frames()")
        if (
            isinstance(count, bool)
            or not isinstance(count, (int, np.integer))
            or count < 1
        ):
            raise ValueError("count must be a positive integer")

        if action is None:
            buttons = np.zeros((self.players, self.num_buttons), dtype=np.uint8)
            self._set_sticks()
        else:
            buttons = self._prepare_action(action)
        for _ in range(count):
            self._step_emulator(buttons, frame_advance=True)

        self.data.update_ram(update_scenario=False)
        ob = self._update_obs()
        if self.render_mode == "human":
            self.render()
        return ob

    def step(self, a):
        """Advance one emulator frame and return Gymnasium step outputs."""
        if self.img is None and self.ram is None:
            raise RuntimeError("Please call env.reset() before env.step()")

        self._step_emulator(self._prepare_action(a))
        self.data.update_ram()
        ob = self._update_obs()
        rew, done, info = self.compute_step()

        if self.render_mode == "human":
            self.render()

        return ob, rew, bool(done), False, dict(info)

    def reset(self, seed=None, options=None):
        """Reset emulator state and return the initial observation and info."""
        super().reset(seed=seed)

        if self.initial_state:
            self.em.set_state(self.initial_state)
        if self.movie_path is not None:
            rel_statename = os.path.splitext(
                os.path.basename(self.statename or "poweron"),
            )[0]
            self.record_movie(
                os.path.join(
                    self.movie_path,
                    "%s-%s-%06d.bk2" % (self.gamename, rel_statename, self.movie_id),
                ),
            )
            self.movie_id += 1
        if self._movie_pending:
            self._start_movie(reset=True)
        self._set_sticks()
        for p in range(self.players):
            self.em.set_button_mask(np.zeros([self.num_buttons], np.uint8), p)
        self.em.step()
        if self.movie:
            self.movie.step()
        self.data.reset()
        self.data.update_ram()

        if self.render_mode == "human":
            self.render()

        return self._update_obs(), {}

    def render(self):
        """Render the current frame in human mode or return an RGB array."""
        mode = self.render_mode

        img = self.img
        if img is None:
            img = self.get_screen(apply_rotation=True)
        if mode == "rgb_array":
            return img
        elif mode == "human":
            if self.viewer is None:
                from stable_retro.rendering import SimpleImageViewer

                self.viewer = SimpleImageViewer()
            self.viewer.imshow(img, rotation=0)
            return self.viewer.isopen

    def close(self):
        """Finish an active recording and release emulator and viewer resources."""
        self.stop_record()
        if hasattr(self, "em"):
            del self.em
        if self.viewer:
            self.viewer.close()

    def get_action_meaning(self, act):
        """Return human-readable button names for an encoded action."""
        actions = []
        for p, action in enumerate(self.action_to_array(act)):
            actions.append(
                [self.buttons[i] for i in np.extract(action, np.arange(len(action)))],
            )
        if self.players == 1:
            return actions[0]
        return actions

    def set_value(self, name, val):
        self.data.set_value(name, val)

    def get_ram(self):
        """Return concatenated emulator RAM blocks as a uint8 array."""
        blocks = []
        for offset in sorted(self.data.memory.blocks):
            arr = np.frombuffer(self.data.memory.blocks[offset], dtype=np.uint8)
            blocks.append(arr)
        return np.concatenate(blocks)

    def get_screen(self, player=0, apply_rotation=False):
        """Return the current screen, optionally cropped and rotation-corrected."""
        img = self.em.get_screen()
        x, y, w, h = self.data.crop_info(player)
        if not w or x + w > img.shape[1]:
            w = img.shape[1]
        else:
            w += x
        if not h or y + h > img.shape[0]:
            h = img.shape[0]
        else:
            h += y
        if x == 0 and y == 0 and w == img.shape[1] and h == img.shape[0]:
            result = img
        else:
            result = img[y:h, x:w]
        if apply_rotation:
            result = self._apply_rotation(result)
        return result

    def load_state(self, statename, inttype=retro.data.Integrations.DEFAULT):
        """Load a named save-state file into ``self.initial_state``."""
        if not statename.endswith(".state"):
            statename += ".state"

        with gzip.open(
            retro.data.get_file_path(self.gamename, statename, inttype),
            "rb",
        ) as fh:
            self.initial_state = fh.read()

        self.statename = statename

    def compute_step(self):
        """Compute reward, done flag, and info dictionary from current RAM data."""
        if self.players > 1 and self.multi_rewards:
            reward = [self.data.current_reward(p) for p in range(self.players)]
        else:
            reward = self.data.current_reward()
        done = self.data.is_done()
        return reward, done, self.data.lookup_all()

    def record_movie(self, path):
        """Start recording gameplay input to a BK2 movie at ``path``."""
        self._check_recording()
        self.movie = retro.Movie(path, True, self.players)
        self.movie.configure(self.gamename, self.em)
        self._movie_pending = True

    def stop_record(self):
        """Stop movie recording and clear recording state."""
        self._movie_pending = False
        self.movie_path = None
        self.movie_id = 0
        if self.movie:
            self.movie.close()
            self.movie = None

    def auto_record(self, path=None):
        """Enable automatic per-episode movie recording to a directory."""
        self._check_recording()
        if not path:
            path = os.getcwd()
        self.movie_path = path

    def _check_recording(self):
        if self.num_sticks:
            raise ValueError("BK2 recording cannot capture experimental analog inputs")
