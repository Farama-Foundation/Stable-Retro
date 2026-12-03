"""Qualified Stella Atari 2600 CUDA cartridge profiles."""

import json
from pathlib import Path

from stable_retro.gpu.reference import ReferenceBatch


class Atari2600Batch(ReferenceBatch):
    """Stella NTSC consoles with RIOT RAM and hardware-timed paddle inputs."""

    references = json.loads(
        Path(__file__).with_name("atari2600_profiles.json").read_text(),
    )
    system = "Atari2600"
    native_module = "stable_retro._atari2600_cuda"
    ram_base = 0x80
    ram_size = 128
    image_shape = (210, 160)
