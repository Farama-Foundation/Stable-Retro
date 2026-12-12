"""Strict, device-independent compilation of the supported JSON scenario subset."""

import hashlib
import json
import re

import numpy as np

from stable_retro._retro import _scenario_reward_order

OPERATIONS = (
    "",
    "equal",
    "negative-equal",
    "not-equal",
    "less-than",
    "greater-than",
    "less-or-equal",
    "greater-or-equal",
    "nonzero",
    "zero",
    "positive",
    "negative",
    "sign",
)


def _object(value, allowed, where):
    if not isinstance(value, dict):
        raise ValueError(f"{where} must be a JSON object")
    extra = value.keys() - allowed
    if extra:
        raise ValueError(
            f"Unsupported GPU {where} fields: {sorted(extra)} (Lua is unsupported)",
        )
    return value


def _integer(value, where):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{where} must be an integer")
    if not -(2**62) <= value < 2**62:
        raise ValueError(f"{where} is outside the supported integer range")
    return value


class ScenarioProgram:
    """Compile JSON into bounded arrays shared by CUDA and future HIP backends."""

    def __init__(self, data, scenario, *, ram_base, ram_size, ram_blocks=None):
        _object(data, {"info"}, "data")
        _object(scenario, {"reward", "rewards", "done"}, "scenario")
        if "rewards" in scenario:
            if "reward" in scenario:
                raise ValueError("GPU scenarios cannot combine reward and rewards")
            players = scenario["rewards"]
            if not isinstance(players, list) or not 1 <= len(players) <= 4:
                raise ValueError("rewards must contain one to four player definitions")
            # The one-player API returns player zero's scalar. Validate every
            # definition so unsupported scripts cannot silently become no-ops.
            for reward in players[1:]:
                ScenarioProgram(
                    data,
                    {"reward": reward},
                    ram_base=ram_base,
                    ram_size=ram_size,
                    ram_blocks=ram_blocks,
                )
            scenario = {"reward": players[0], "done": scenario.get("done", {})}
        info = data.get("info", {})
        if not isinstance(info, dict) or not 1 <= len(info) <= 64:
            raise ValueError("GPU scenarios require between 1 and 64 RAM variables")
        self.names = tuple(sorted(info))
        variables = []
        for name in self.names:
            spec = _object(info[name], {"address", "type"}, f"variable {name}")
            dtype = spec.get("type", "")
            match = re.fullmatch(r"([<>|])([uind])([1-8])", dtype)
            if match is None:
                raise ValueError(f"Unsupported GPU data type: {dtype}")
            endian, kind, width = match.groups()
            width = int(width)
            if (endian == "|" and width != 1) or (kind in "ui" and width > 4):
                raise ValueError(f"Unsupported GPU data type: {dtype}")
            address = _integer(spec.get("address"), "RAM address")
            offset = address - ram_base
            if ram_blocks is not None:
                packed = 0
                for base, length in ram_blocks:
                    if base <= address and address + width <= base + length:
                        offset = packed + address - base
                        break
                    packed += length
                else:
                    raise ValueError(
                        f"Variable {name} is outside the supported RAM region",
                    )
            if offset < 0 or offset + width > ram_size:
                raise ValueError(f"Variable {name} is outside the supported RAM region")
            variables.append((offset, width, int(endian == ">"), "uind".index(kind)))
        self.variables = np.array(variables, dtype=np.int64)
        self.ram_size = ram_size

        reward = _object(scenario.get("reward", {}), {"variables", "time"}, "reward")
        reward_vars = reward.get("variables", {})
        if not isinstance(reward_vars, dict):
            raise ValueError("reward.variables must be a JSON object")
        terms, weights = [], []
        names = sorted(reward_vars)
        for name in names:
            term, weight = self._reward(name, reward_vars[name])
            terms.append(term)
            weights.append(weight)
        if "time" in reward:
            term, weight = self._reward(None, reward["time"])
            terms.append(term)
            weights.append(weight)
        if len(terms) > 64:
            raise ValueError("GPU scenarios support at most 64 reward terms")
        self.rewards = np.array(terms, dtype=np.int64).reshape(-1, 4)
        self.weights = np.array(weights, dtype=np.float32).reshape(-1, 2)
        instructions = []
        self._done(scenario.get("done", {}), instructions, 0)
        self.done = np.array(instructions, dtype=np.int64).reshape(-1, 6)
        # Snapshot v1 hashes variables lexically, followed by the time term.
        self.sha256 = hashlib.sha256(
            json.dumps(self.names).encode()
            + self.variables.tobytes()
            + self.rewards.tobytes()
            + self.weights.tobytes()
            + self.done.tobytes(),
        ).hexdigest()

        indices = {name: i for i, name in enumerate(names)}
        # CPU Scenario starts with time, then iterates its native reward map.
        order = [len(names)] if "time" in reward else []
        order.extend(indices[name] for name in _scenario_reward_order(names))
        self.rewards = self.rewards[order]
        self.weights = self.weights[order]

    def _term(self, name, spec, default_measurement):
        if name is not None and name not in self.names:
            raise ValueError(f"Unknown GPU scenario variable: {name}")
        measurement = spec.get("measurement", default_measurement)
        operation = spec.get("op", "")
        if measurement not in ("absolute", "delta") or operation not in OPERATIONS:
            raise ValueError(
                f"Unsupported measurement/operation: {measurement}/{operation}",
            )
        return (
            -1 if name is None else self.names.index(name),
            int(measurement == "delta"),
            OPERATIONS.index(operation),
            _integer(spec.get("reference", 0), "operation reference"),
        )

    def _reward(self, name, spec):
        _object(
            spec,
            {"measurement", "op", "reference", "reward", "penalty"},
            "reward term",
        )
        weights = (spec.get("reward", 0), spec.get("penalty", 0))
        for weight in weights:
            if (
                isinstance(weight, bool)
                or not isinstance(weight, (int, float))
                or not np.isfinite(weight)
                or abs(weight) > np.finfo(np.float32).max
            ):
                raise ValueError("Reward coefficients must be finite float32 values")
        return self._term(name, spec, "delta"), weights

    def _done(self, node, instructions, depth):
        if depth > 16 or len(instructions) >= 128:
            raise ValueError("GPU done expression is too large")
        _object(node, {"variables", "nodes", "condition"}, "done node")
        condition = node.get("condition", "any")
        if condition not in ("any", "all"):
            raise ValueError(f"Unsupported done condition: {condition}")
        variables, nodes = node.get("variables", {}), node.get("nodes", {})
        if not isinstance(variables, dict) or not isinstance(nodes, dict):
            raise ValueError("Done variables and nodes must be JSON objects")
        for name, spec in sorted(variables.items()):
            _object(spec, {"measurement", "op", "reference"}, "done term")
            instructions.append((0, *self._term(name, spec, "absolute"), 0))
        for child in nodes.values():
            self._done(child, instructions, depth + 1)
        instructions.append(
            (1 if condition == "any" else 2, 0, 0, 0, 0, len(variables) + len(nodes)),
        )
        if len(instructions) > 128:
            raise ValueError("GPU done expression is too large")

    def read(self, ram):
        """Host reference decoder; ordinary stepping evaluates the program on CUDA."""
        ram = np.asarray(ram)
        if ram.ndim != 2 or ram.shape[1] != self.ram_size or ram.dtype != np.uint8:
            raise ValueError("RAM must be a uint8 array of shape (num_envs, ram_size)")
        result = np.zeros((len(ram), len(self.names)), dtype=np.int64)
        for index, (offset, width, big_endian, kind) in enumerate(self.variables):
            order = range(width) if big_endian else range(width - 1, -1, -1)
            for byte in order:
                value = ram[:, offset + byte].astype(np.int64)
                if kind == 2:
                    result[:, index] = result[:, index] * 10 + (value & 15) % 10
                elif kind == 3:
                    result[:, index] = (
                        result[:, index] * 100
                        + (value >> 4) % 10 * 10
                        + (value & 15) % 10
                    )
                else:
                    result[:, index] = result[:, index] * 256 + value
            if kind == 1:
                negative = result[:, index] >= 2 ** (8 * width - 1)
                result[negative, index] -= 2 ** (8 * width)
        return result
