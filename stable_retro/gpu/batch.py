"""Qualified FCEUmm CUDA consoles."""

from stable_retro.gpu.actions import action_table
from stable_retro.gpu.reference import DeviceArray, ReferenceBatch


class NesBatch(ReferenceBatch):
    """The NES uses 2 KiB of CPU RAM and an eight-pixel overscan crop."""

    system = "Nes"
    native_module = "stable_retro._nes_cuda"
    ram_base = 0
    ram_size = 2048
    image_shape = (224, 240)
    max_envs = 65536
    references = {
        "SuperMarioBros-Nes-v0": {
            "rom_sha1": "ea343f4e445a9050d4b4fbac2c77d0693b1d0922",
            "states": {
                "Level1-1": "44d7fade12fe2540342538a28d9af65f204897d5bfc478fedc5148917624a5d7",
            },
        },
    }

    def _make_action_tables(self, scenario_config):
        # FCEUmm consumes NES controller bytes in a different button order.
        masks = action_table("Nes", self._filtered)
        native = ((masks & 0xFC) | ((masks & 1) << 1) | ((masks >> 8) & 1)).astype(
            "uint8",
        )
        return masks, native

    def _fault_details(self, codes):
        # The diagnostic interface also records the 6502 program counter.
        return self._cuda_module.CudaBatch.faults(self._native)

    def render(self):
        return super().render()[:, 8:-8, 8:-8].copy()

    def _rgb_device(self):
        raw = self._native.frames_device()
        pointer = raw.__cuda_array_interface__["data"][0] + (8 * 256 + 8) * 3
        return DeviceArray(
            raw,
            pointer,
            (self.num_envs, 224, 240, 3),
            "|u1",
            (240 * 256 * 3, 256 * 3, 3, 1),
        )

    def _state_metadata(self):
        # Existing NES checkpoints identify the fixed mapping by the filtered-actions flag.
        metadata = super()._state_metadata()
        del metadata["actions_sha256"]
        return dict(metadata, filtered_actions=self._filtered)
