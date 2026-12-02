"""Reference integrations for the separately qualified Genesis CUDA machine."""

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
from stable_retro.gpu.batch import DeviceArray
from stable_retro.gpu.scenario import ScenarioProgram

REFERENCES = json.loads(Path(__file__).with_name("genesis_profiles.json").read_text())


class GenesisBatch:
    """Independent Genesis consoles with canonical big-endian RAM observations.

    Unlike the CPU core's host-word RAM layout, bytes follow emulated addresses
    directly. One step advances one frame; episode endings never auto-reset.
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
        if game not in REFERENCES:
            raise NotImplementedError("Only qualified Genesis references are supported")
        reference = REFERENCES[game]
        if (
            isinstance(num_envs, bool)
            or not isinstance(num_envs, int)
            or not 1 <= num_envs <= 4096
        ):
            raise ValueError("Genesis num_envs must be an integer in 1..4096")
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
                "GPU batches support ALL or FILTERED MultiBinary actions",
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

        scenario_config = configuration(scenario, "scenario")
        if not isinstance(scenario_config, dict):
            raise ValueError("GPU scenario must be a JSON object")
        groups = scenario_config.pop(
            "actions",
            retro.get_system_info("Genesis")["actions"],
        )
        crop = scenario_config.pop("crop", [0, 0, 0, 0])
        if (
            not isinstance(crop, list)
            or len(crop) != 4
            or any(type(value) is not int or value != 0 for value in crop)
        ):
            raise NotImplementedError(
                "Genesis GPU scenarios currently support only the no-op crop",
            )
        self._filtered = use_restricted_actions == retro.Actions.FILTERED
        self._action_table = action_table("Genesis", self._filtered, groups=groups)
        self.program = ScenarioProgram(
            configuration(info, "data"),
            scenario_config,
            ram_base=0xFF0000,
            ram_size=65536,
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
        state_name = state.removesuffix(".state") if isinstance(state, str) else None
        if state_name not in reference["states"]:
            raise NotImplementedError(
                f"Only qualified reference starting states for {game} are supported: {state!r}",
            )
        with gzip.open(integration_file(state_name + ".state"), "rb") as stream:
            snapshot = stream.read(1024 * 1024 + 1)
        if len(snapshot) > 1024 * 1024:
            raise ValueError("GPU reference state is too large")
        rom = Path(retro.data.get_romfile_path(game, inttype)).read_bytes()
        self.rom_sha1 = hashlib.sha1(rom).hexdigest()
        self.state_sha256 = hashlib.sha256(snapshot).hexdigest()
        if self.rom_sha1 != reference["rom_sha1"]:
            raise NotImplementedError(
                f"The Genesis prototype requires the reference {game} ROM",
            )
        if self.state_sha256 != reference["states"][state_name]:
            raise NotImplementedError(
                f"Only the unchanged reference {state_name} state is supported",
            )
        try:
            native = import_module("stable_retro._genesis_cuda")
            runtime = import_module("stable_retro._gpu_cuda")
        except (ImportError, OSError) as exc:
            raise RuntimeError(
                "The Genesis CUDA machine and scenario runtime must be built",
            ) from exc
        if not getattr(native, "game_backend_ready", False):
            raise NotImplementedError(
                "The Genesis CUDA whole-machine backend has not passed reference qualification",
            )
        if native.current_device() != 0:
            raise NotImplementedError("The CUDA prototype currently requires device 0")
        self.num_envs = num_envs
        self.gamename = game
        self.system = "Genesis"
        self.buttons = retro.get_system_info(self.system)["buttons"]
        self.num_buttons = len(self.buttons)
        self._obs_type = obs_type
        self._image_format = image_format
        self.single_action_space = gym.spaces.MultiBinary(self.num_buttons)
        shape = (65536,) if obs_type == retro.Observations.RAM else (224, 320, 3)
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
        self._cuda_module = native
        self._native = native.Batch(num_envs, rom, snapshot)
        self._image_processor = (
            runtime.ImageProcessor(num_envs, 224, 320)
            if image_format == "gray84"
            else None
        )
        self._scenario = runtime.ScenarioBatch(
            num_envs,
            65536,
            self.program.variables,
            self.program.rewards,
            self.program.weights,
            self.program.done,
        )
        self._action_encoder = runtime.ActionEncoder(num_envs, self._action_table)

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
        faults = {
            index: int(code) for index, code in enumerate(self._native.faults()) if code
        }
        if faults:
            raise RuntimeError(f"CUDA Genesis emulation fault: {faults}")

    def reset(self, *, seed=None, options=None, mask=None):
        """Restore selected consoles and advance only their initial no-input frame."""
        self._check_open()
        if options:
            raise NotImplementedError("GPU reset options are unsupported")
        if seed is not None:
            self.single_action_space.seed(seed)
        if mask is None:
            mask = np.ones(self.num_envs, dtype=np.uint8)
        else:
            mask = np.asarray(mask)
            if mask.shape != (self.num_envs,) or not np.isin(mask, [0, 1]).all():
                raise ValueError("Reset mask must contain one boolean per environment")
            mask = mask.astype(np.uint8)
        self._native.reset_envs(mask, advance=True)
        self._check_faults()
        self._scenario.evaluate(self._native.ram_device(), mask)
        self._ready[mask.astype(bool)] = True
        return self._observation(), [{} for _ in range(self.num_envs)]

    def encode_actions(self, actions):
        """Return filtered masks in Stable Retro's Genesis button order."""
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
        self._check_ready()
        self._native.step(self.encode_actions(actions))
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
        return self._native.render()

    def observation_device(self):
        self._check_open()
        if self._image_processor is not None:
            return DeviceArray(
                self._image_processor,
                self._image_processor.process(self._native.frames_device()),
                (self.num_envs, 84, 84, 1),
                "|u1",
            )
        return (
            self._native.ram_device()
            if self._obs_type == retro.Observations.RAM
            else self._native.frames_device()
        )

    def step_device(self, action_masks):
        """Step CUDA masks, returning borrowed views owned by the native allocations."""
        self._check_ready()
        pointer = self._action_encoder.encode(action_masks)
        encoded = DeviceArray(self._action_encoder, pointer, (self.num_envs,), "<u2")
        self._native.step_device(encoded)
        self._check_faults()
        self._scenario.evaluate(self._native.ram_device())
        pointers = self._scenario.pointers()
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
            "actions_sha256": hashlib.sha256(self._action_table.tobytes()).hexdigest(),
        }

    def get_state(self):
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

    def close(self):
        self._native = None
        self._scenario = None
        self._action_encoder = None
        self._image_processor = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
