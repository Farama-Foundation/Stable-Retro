"""Qualified Genesis CUDA cartridge profiles."""

import json
from pathlib import Path

from stable_retro.gpu.reference import ReferenceBatch

REFERENCES = json.loads(Path(__file__).with_name("genesis_profiles.json").read_text())


class GenesisBatch(ReferenceBatch):
    """Genesis consoles with canonical big-endian RAM and explicit resets."""

    references = REFERENCES
    system = "Genesis"
    native_module = "stable_retro._genesis_cuda"
    ram_base = 0xFF0000
    ram_size = 65536
    image_shape = (224, 320)

    def _capture_machine(self):
        return self._native.capture_state(as_bytes=True)
