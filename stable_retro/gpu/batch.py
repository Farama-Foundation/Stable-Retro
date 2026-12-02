"""Batched FCEUmm CUDA prototype; the existing CPU RetroEnv is not involved."""

import gzip
import hashlib
import json
import sys
from importlib import import_module
from pathlib import Path

import gymnasium as gym
import numpy as np

import stable_retro as retro
from stable_retro.gpu.actions import action_table
from stable_retro.gpu.scenario import ScenarioProgram


class DeviceArray:
    """Borrowed CUDA view. Its owner survives until all views are released."""

    def __init__(self, owner, pointer, shape, typestr, strides=None):
        self._owner = owner
        self.__cuda_array_interface__ = {
            "version": 3,
            "shape": tuple(shape),
            "strides": strides,
            "typestr": typestr,
            "data": (pointer, False),
            "stream": 1,
        }


class NesBatch:
    """One independent console per batch element, one frame per step, no auto-reset.

    RAM observations expose the 2 KiB CPU RAM window, not RetroEnv's concatenated
    cartridge RAM. Image observations match FCEU's default 8-pixel overscan crop.
    Device views are borrowed and change on the next step/reset.
    """

    metadata = {"render_modes": ["rgb_array"], "render_fps": 60}
    render_mode = "rgb_array"

    def __init__(
        self,
        game,
        num_envs,
        *,
        state=retro.State.DEFAULT,
        obs_type=retro.Observations.RAM,
        image_format="rgb",
        use_restricted_actions=retro.Actions.FILTERED,
        scenario=None,
        info=None,
        inttype=retro.data.Integrations.DEFAULT,
    ):
        if (
            isinstance(num_envs, bool)
            or not isinstance(num_envs, int)
            or not 1 <= num_envs <= 65536
        ):
            raise ValueError("num_envs must be an integer in 1..65536")
        if obs_type not in (retro.Observations.RAM, retro.Observations.IMAGE):
            raise ValueError("GPU observations must be RAM or IMAGE")
        if image_format not in ("rgb", "gray84") or (
            image_format != "rgb" and obs_type != retro.Observations.IMAGE
        ):
            raise ValueError(
                "image_format must be rgb, or gray84 with IMAGE observations",
            )
        if use_restricted_actions not in (retro.Actions.ALL, retro.Actions.FILTERED):
            raise NotImplementedError(
                "GPU batches initially support ALL or FILTERED MultiBinary actions",
            )

        def integration_file(name):
            return Path(retro.data.get_file_path(game, name, inttype))

        def configuration(name, default):
            name = name or default
            path = (
                Path(name)
                if name.endswith(".json")
                else integration_file(name + ".json")
            )
            return json.loads(path.read_text())

        self.program = ScenarioProgram(
            configuration(info, "data"),
            configuration(scenario, "scenario"),
            ram_base=0,
            ram_size=2048,
        )
        self._program_sha256 = hashlib.sha256(
            json.dumps(self.program.names).encode()
            + self.program.variables.tobytes()
            + self.program.rewards.tobytes()
            + self.program.weights.tobytes()
            + self.program.done.tobytes(),
        ).hexdigest()
        if state == retro.State.DEFAULT:
            state = json.loads(integration_file("metadata.json").read_text())[
                "default_state"
            ]
        if state not in ("Level1-1", "Level1-1.state"):
            raise NotImplementedError(
                "Only the reference Level1-1 FCEU state importer is qualified",
            )
        state_path = integration_file("Level1-1.state")
        with gzip.open(state_path, "rb") as stream:
            snapshot = stream.read(1024 * 1024 + 1)
        if len(snapshot) > 1024 * 1024:
            raise ValueError("GPU reference state is too large")
        rom = Path(retro.data.get_romfile_path(game, inttype)).read_bytes()
        self.rom_sha1 = hashlib.sha1(rom).hexdigest()
        if self.rom_sha1 != "ea343f4e445a9050d4b4fbac2c77d0693b1d0922":
            raise NotImplementedError(
                "This prototype requires the reference NTSC Super Mario Bros. ROM",
            )
        self.state_sha256 = hashlib.sha256(snapshot).hexdigest()
        if (
            self.state_sha256
            != "44d7fade12fe2540342538a28d9af65f204897d5bfc478fedc5148917624a5d7"
        ):
            raise NotImplementedError(
                "Only the unchanged reference Level1-1 state is qualified",
            )
        self.num_envs = num_envs
        self.gamename = game
        self.system = "Nes"
        self.buttons = retro.get_system_info("Nes")["buttons"]
        self.num_buttons = len(self.buttons)
        self._filtered = use_restricted_actions == retro.Actions.FILTERED
        masks = action_table("Nes", self._filtered)
        self._action_table = (
            (masks & 0xFC) | ((masks & 1) << 1) | ((masks >> 8) & 1)
        ).astype(np.uint8)
        self._obs_type = obs_type
        self._image_format = image_format
        self.single_action_space = gym.spaces.MultiBinary(self.num_buttons)
        shape = (2048,) if obs_type == retro.Observations.RAM else (224, 240, 3)
        if image_format == "gray84":
            shape = (84, 84, 1)
        self.single_observation_space = gym.spaces.Box(
            0,
            255,
            shape=shape,
            dtype=np.uint8,
        )
        self.action_space = self.single_action_space
        self.observation_space = self.single_observation_space
        self._ready = np.zeros(num_envs, dtype=bool)
        native = import_module("stable_retro._nes_cuda")
        runtime = import_module("stable_retro._gpu_cuda")
        if native.current_device() != 0:
            raise NotImplementedError("The CUDA prototype currently requires device 0")
        self._image_processor = (
            runtime.ImageProcessor(num_envs, 224, 240)
            if image_format == "gray84"
            else None
        )
        self._cuda_module = native
        self._native = native.CudaBatch(num_envs, 1, rom, snapshot)
        self._scenario = runtime.ScenarioBatch(
            num_envs,
            2048,
            self.program.variables,
            self.program.rewards,
            self.program.weights,
            self.program.done,
        )

    def _check_open(self):
        if self._native is None:
            raise RuntimeError("GPU batch is closed")
        if self._cuda_module.current_device() != 0:
            raise RuntimeError("The CUDA device changed during this batch's lifetime")

    def _check_ready(self):
        self._check_open()
        if not self._ready.all():
            raise RuntimeError("Call reset() for every environment before stepping")

    def _check_faults(self):
        faults = self._native.faults(clear=False)
        if faults:
            raise RuntimeError(
                f"FCEUmm CUDA fault (environment: (PC, negative fault code); -1 means instruction budget): {faults}",
            )

    def _mask(self, mask):
        if mask is None:
            return np.ones(self.num_envs, dtype=np.uint8)
        mask = np.asarray(mask)
        if mask.shape != (self.num_envs,) or not np.isin(mask, [0, 1]).all():
            raise ValueError("Reset mask must contain one boolean per environment")
        return mask.astype(np.uint8)

    def reset(self, *, seed=None, options=None, mask=None):
        """Restore selected consoles and advance their initial no-input frame."""
        self._check_open()
        if options:
            raise NotImplementedError("GPU reset options are unsupported")
        if seed is not None:
            self.single_action_space.seed(seed)
        mask = self._mask(mask)
        self._native.reset_envs(mask, advance=True)
        self._scenario.evaluate(self._native.ram_device(), mask)
        self._ready[mask.astype(bool)] = True
        self._check_faults()
        return self._observation(), [{} for _ in range(self.num_envs)]

    def encode_actions(self, actions):
        """Translate Stable Retro's MultiBinary button order to NES controller bytes."""
        actions = np.asarray(actions)
        if (
            actions.shape != (self.num_envs, self.num_buttons)
            or not np.isin(actions, [0, 1]).all()
        ):
            raise ValueError(
                "Actions must be binary with shape (num_envs, num_buttons)",
            )
        masks = np.sum(
            actions.astype(np.uint16)
            * (1 << np.arange(self.num_buttons, dtype=np.uint16)),
            axis=1,
            dtype=np.uint16,
        )
        return self._action_table[masks]

    def step(self, actions):
        """Return observations, rewards, terminated, truncated, and per-env info."""
        self._check_ready()
        self._native.step(
            self.encode_actions(actions),
            render_frame=False,
            copy_obs=False,
        )
        self._check_faults()
        self._scenario.evaluate(self._native.ram_device())
        result = self._scenario.results()
        info = [
            {name: int(value) for name, value in zip(self.program.names, row)}
            for row in result["values"]
        ]
        return (
            self._observation(),
            result["rewards"],
            result["dones"].astype(bool),
            np.zeros(self.num_envs, dtype=bool),
            info,
        )

    def _observation(self):
        if self._image_processor is not None:
            self.observation_device()
            return self._image_processor.download()
        return (
            self.get_ram()
            if self._obs_type == retro.Observations.RAM
            else self.render()
        )

    def get_ram(self):
        self._check_open()
        return self._native.ram()

    def render(self):
        self._check_open()
        return self._native.render()[:, 8:-8, 8:-8].copy()

    def observation_device(self):
        """Return a borrowed CUDA observation; synchronize before external consumption."""
        self._check_open()
        if self._obs_type == retro.Observations.RAM:
            return self._native.ram_device()
        self._native.render_device()
        raw = self._native.frames_device()
        pointer = raw.__cuda_array_interface__["data"][0] + (8 * 256 + 8) * 3
        rgb = DeviceArray(
            raw,
            pointer,
            (self.num_envs, 224, 240, 3),
            "|u1",
            (240 * 256 * 3, 256 * 3, 3, 1),
        )
        if self._image_processor is not None:
            return DeviceArray(
                self._image_processor,
                self._image_processor.process(rgb),
                (self.num_envs, 84, 84, 1),
                "|u1",
            )
        return rgb

    def step_device(self, action_masks):
        """Step contiguous CUDA uint16/int64 masks in Stable Retro button order.

        Outputs are borrowed CUDA views, not a GPU-native rollout buffer.
        This synchronous API checks emulator faults but never auto-resets.
        """
        self._check_ready()
        self._scenario.encode_actions(action_masks, self._filtered)
        pointers = self._scenario.pointers()
        encoded = DeviceArray(
            self._scenario,
            pointers["actions"],
            (self.num_envs,),
            "|u1",
        )
        self._native.step_device(encoded, auto_reset=False, synchronize=True)
        self._check_faults()
        self._scenario.evaluate(self._native.ram_device())
        return {
            "observations": self.observation_device(),
            "rewards": DeviceArray(
                self._scenario,
                pointers["rewards"],
                (self.num_envs,),
                "<f4",
            ),
            "terminated": DeviceArray(
                self._scenario,
                pointers["dones"],
                (self.num_envs,),
                "|b1",
            ),
            "truncated": DeviceArray(
                self._scenario,
                pointers["truncated"],
                (self.num_envs,),
                "|b1",
            ),
            "values": DeviceArray(
                self._scenario,
                pointers["values"],
                (self.num_envs, len(self.program.names)),
                "<i8",
            ),
        }

    def close(self):
        """Release resources after borrowed views have also been released."""
        self._native = None
        self._scenario = None
        self._image_processor = None

    def _state_metadata(self):
        return {
            "format": "stable-retro-gpu",
            "version": 1,
            "backend": "cuda",
            "system": self.system,
            "num_envs": self.num_envs,
            "rom_sha1": self.rom_sha1,
            "initial_state_sha256": self.state_sha256,
            "scenario_sha256": self._program_sha256,
            "filtered_actions": self._filtered,
        }

    def get_state(self):
        """Capture a versioned whole-batch snapshot as metadata and named byte arrays."""
        self._check_ready()
        if sys.byteorder != "little":
            raise NotImplementedError(
                "GPU snapshot format v1 requires a little-endian host",
            )
        return {
            "metadata": self._state_metadata(),
            "machine": self._native.capture_state(),
            "scenario": self._scenario.capture_state(),
        }

    def set_state(self, state):
        """Validate every field before restoring machine and scenario state together."""
        self._check_open()
        if not isinstance(state, dict) or state.keys() != {
            "metadata",
            "machine",
            "scenario",
        }:
            raise ValueError("Invalid GPU snapshot container")
        if state["metadata"] != self._state_metadata() or sys.byteorder != "little":
            raise ValueError(
                "GPU snapshot version, ROM, scenario, or batch configuration mismatch",
            )
        self._native.validate_state(state["machine"])
        self._scenario.validate_state(state["scenario"])
        self._native.restore_state(state["machine"])
        self._scenario.restore_state(state["scenario"])
        self._ready[:] = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
