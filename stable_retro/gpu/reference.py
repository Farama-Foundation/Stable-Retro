"""Shared batch API for ROM and state qualified CUDA machines."""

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

    def __dlpack_device__(self):
        from stable_retro import _gpu_cuda

        pointer = self.__cuda_array_interface__["data"][0]
        return (2, _gpu_cuda.view_device(pointer))

    def __dlpack__(self, stream=None):
        from stable_retro import _gpu_cuda

        return _gpu_cuda.export_dlpack(self)


class ReferenceBatch:
    """Independent CUDA consoles with a pinned ROM and CPU starting state."""

    supports_active_mask = False
    max_envs = 4096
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
        if game not in self.references:
            raise NotImplementedError(
                f"Only qualified {self.system} references are supported",
            )
        reference = self.references[game]
        if (
            isinstance(num_envs, bool)
            or not isinstance(num_envs, int)
            or not 1 <= num_envs <= self.max_envs
        ):
            raise ValueError(
                f"{self.system} num_envs must be an integer in 1..{self.max_envs}",
            )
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
        self._filtered = use_restricted_actions == retro.Actions.FILTERED
        self._action_table = self._make_action_table(scenario_config)
        self.program = ScenarioProgram(
            configuration(info, "data"),
            scenario_config,
            ram_base=self.ram_base,
            ram_size=self.ram_size,
            ram_blocks=getattr(self, "ram_blocks", None),
        )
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
                f"The {self.system} prototype requires the reference {game} ROM",
            )
        if self.state_sha256 != reference["states"][state_name]:
            raise NotImplementedError(
                f"Only the unchanged reference {state_name} state is supported",
            )
        try:
            native = import_module(self.native_module)
            runtime = import_module("stable_retro._gpu_cuda")
        except (ImportError, OSError) as exc:
            raise RuntimeError(
                f"The {self.system} CUDA machine and scenario runtime must be built",
            ) from exc
        if not getattr(native, "game_backend_ready", False):
            raise NotImplementedError(
                f"The {self.system} CUDA whole-machine backend has not passed reference qualification",
            )
        if native.current_device() != 0:
            raise NotImplementedError("The CUDA prototype currently requires device 0")
        self.num_envs = num_envs
        self.gamename = game
        self.buttons = retro.get_system_info(self.system)["buttons"]
        self.num_buttons = len(self.buttons)
        self._obs_type = obs_type
        self._image_format = image_format
        self.single_action_space = gym.spaces.MultiBinary(self.num_buttons)
        shape = (
            (self.ram_size,)
            if obs_type == retro.Observations.RAM
            else (*self.image_shape, 3)
        )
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
            runtime.ImageProcessor(num_envs, *self.image_shape)
            if image_format == "gray84"
            else None
        )
        self._scenario = runtime.ScenarioBatch(
            num_envs,
            self.ram_size,
            self.program.variables,
            self.program.rewards,
            self.program.weights,
            self.program.done,
        )
        self._action_encoder = runtime.ActionEncoder(num_envs, self._action_table)

    def _make_action_table(self, scenario_config):
        groups = scenario_config.pop(
            "actions",
            retro.get_system_info(self.system)["actions"],
        )
        crop = scenario_config.pop("crop", [0, 0, 0, 0])
        if (
            not isinstance(crop, list)
            or len(crop) != 4
            or any(type(value) is not int or value != 0 for value in crop)
        ):
            raise NotImplementedError(
                f"{self.system} GPU scenarios currently support only the no-op crop",
            )
        return action_table(self.system, self._filtered, groups=groups)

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
        codes = self._native.faults()
        if codes.any():
            faults = self._fault_details(codes)
            raise RuntimeError(f"CUDA {self.system} emulation fault: {faults}")

    def _fault_details(self, codes):
        return {int(i): int(codes[i]) for i in np.flatnonzero(codes)}

    def reset(self, *, seed=None, options=None, mask=None, selected_only=False):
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
        indices = np.flatnonzero(mask) if selected_only else None
        obs = self._observation(indices)
        return obs, [{} for _ in range(len(obs))]

    def encode_actions(self, actions):
        """Return filtered masks in the platform button order."""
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

    def _step_encoded(self, masks, active=None):
        if active is None:
            self._native.step(masks)
        else:
            self._native.step(masks, active)
        return self._collect_step_results()

    def _collect_step_results(self):
        self._check_faults()
        self._scenario.evaluate(self._native.ram_device())
        return self._scenario.download_step_results()

    def get_infos(self, indices=None):
        """Read current scenario values for all lanes or selected integer indices."""
        self._check_ready()
        if indices is not None:
            indices = np.asarray(indices)
            if indices.ndim != 1 or (indices.size and indices.dtype.kind not in "iu"):
                raise ValueError("Expected integer lane indices")
            indices = np.ascontiguousarray(indices, dtype=np.int64)
        return [
            dict(zip(self.program.names, map(int, row)))
            for row in self._scenario.download_values(indices)
        ]

    def step(self, actions, *, with_info=True):
        self._check_ready()
        result = self._step_encoded(self.encode_actions(actions))
        infos = self.get_infos() if with_info else [{} for _ in range(self.num_envs)]
        return (
            self._observation(),
            result["rewards"],
            result["dones"].astype(bool),
            np.zeros(self.num_envs, dtype=bool),
            infos,
        )

    def _observation(self, indices=None, previous=None):
        if self._image_processor is not None:
            self._image_processor.process(self._rgb_device(), indices, previous)
            return self._image_processor.download()
        obs = (
            self.get_ram()
            if self._obs_type == retro.Observations.RAM
            else self.render()
        )
        return obs if indices is None else obs[indices]

    def get_ram(self):
        self._check_open()
        return self._native.ram()

    def render(self):
        self._check_open()
        return self._native.render()

    def _rgb_device(self):
        return self._native.frames_device()

    def observation_device(self):
        self._check_open()
        if self._image_processor is not None:
            return DeviceArray(
                self._image_processor,
                self._image_processor.process(self._rgb_device()),
                (self.num_envs, 84, 84, 1),
                "|u1",
            )
        return (
            self._native.ram_device()
            if self._obs_type == retro.Observations.RAM
            else self._rgb_device()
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
            "scenario_sha256": self.program.sha256,
            "actions_sha256": hashlib.sha256(self._action_table.tobytes()).hexdigest(),
        }

    def _capture_machine(self):
        return self._native.capture_state()

    def get_state(self):
        self._check_ready()
        if sys.byteorder != "little":
            raise NotImplementedError(
                "GPU snapshot format v1 requires a little-endian host",
            )
        return {
            "metadata": self._state_metadata(),
            "machine": self._capture_machine(),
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
        self._scenario.restore_state(state["scenario"], self._native.ram_device())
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
