"""DMG Gambatte host diagnostic and Battle Bull's CUDA batch."""

import hashlib

import numpy as np

from stable_retro.gpu.reference import ReferenceBatch

GAME = "BattleBull-GameBoy-v0"
STATE = "1Player.Engine.Level1"
ROM_SHA1 = "a553b2cf2a5d223b6ac8aca4e9fd65b65087a1f4"
STATE_SHA256 = "7151b7b44160a297b4130419e15e5e273b0a3cf4e6faaba2a957169a50c402bb"
_V1_RESET = 512
_V1_SKIP_FRAME = 513
# CPU AddressSpace order, including the zero-backed unmapped SRAM descriptor.
BLOCKS = (
    (0x8000, 8192),
    (0xA000, 8192),
    (0xC000, 4096),
    (0xD000, 4096),
    (0xFE00, 160),
    (0xFF80, 128),
)


class GambatteHost:
    """One relocatable Gambatte instance. The CUDA loader uses it for CPU-state import."""

    def __init__(self, bytecode, rom, legacy=None):
        try:
            import wasmtime
        except ImportError as exc:
            raise RuntimeError(
                "Install wasmtime to initialize the Game Boy CUDA core",
            ) from exc
        engine = wasmtime.Engine()
        module = wasmtime.Module(engine, bytecode)
        self.store = wasmtime.Store(engine)
        linker = wasmtime.Linker(engine)

        def unsupported(*args):
            raise wasmtime.Trap("DMG console attempted host I/O")

        for imp in module.imports:
            if imp.module != "wasi_snapshot_preview1" or imp.name not in {
                "fd_close",
                "fd_write",
                "fd_seek",
                "fd_fdstat_get",
            }:
                raise ValueError(f"Unexpected Gambatte import {imp.module}.{imp.name}")
            linker.define_func(imp.module, imp.name, imp.type, unsupported)
        self.exports = linker.instantiate(self.store, module).exports(self.store)
        self.memory = self.exports["memory"]
        self.exports["_initialize"](self.store)
        rom_ptr = self._copy_bytes(rom)
        if self.exports["loadCartridge"](self.store, rom_ptr, len(rom)) != 0:
            raise ValueError(
                "Unsupported DMG cartridge type, ROM size or RAM configuration",
            )
        self.exports["free"](self.store, rom_ptr)
        self.legacy = None
        if legacy is not None:
            if (
                hashlib.sha1(rom).hexdigest() != ROM_SHA1
                or hashlib.sha256(legacy).hexdigest() != STATE_SHA256
            ):
                raise ValueError("Unqualified Game Boy ROM or starting state")
            if len(legacy) != self.exports["legacySize"](self.store):
                raise ValueError("Incompatible Gambatte legacy state")
            self.legacy = self._copy_bytes(legacy)
        self.video = self.exports["video"](self.store)
        self.regions = tuple(
            self.exports["ramBlock"](self.store, i) for i in range(len(BLOCKS))
        )
        self.battery_size = self.exports["batterySize"](self.store)
        self._frame = self.exports["frame"]

    def _copy_bytes(self, data):
        pointer = self.exports["malloc"](self.store, len(data))
        if not pointer:
            raise MemoryError("Game Boy linear memory exhausted")
        self.memory.write(self.store, data, pointer)
        return pointer

    def step(self, buttons):
        self._frame(self.store, buttons)

    def load_start(self):
        if self.legacy is not None:
            self.exports["loadLegacy"](self.store, self.legacy)
            return
        # libretro preserves battery-backed RAM across a hardware reset.
        address = self.regions[1]
        saved = self.memory.read(self.store, address, address + self.battery_size)
        self.exports["resetConsole"](self.store)
        if saved:
            self.memory.write(self.store, saved, address)

    def image(self):
        return bytes(self.memory.read(self.store))

    def reset_image(self, current):
        # Legacy Gambatte states omit frontend counters and the previous image.
        self.memory.write(self.store, current, 0)
        self.load_start()
        return self.image()

    def render(self):
        pixels = np.frombuffer(
            self.memory.read(self.store, self.video, self.video + 46080),
            "<u2",
        ).reshape(144, 160)
        return np.stack(
            ((pixels & 0xF800) >> 8, (pixels & 0x7E0) >> 3, (pixels & 31) << 3),
            axis=-1,
        ).astype(np.uint8)

    def ram(self):
        return b"".join(
            self.memory.read(self.store, p, p + size) if p else bytes(size)
            for p, (_, size) in zip(self.regions, BLOCKS)
        )


class GameBoyBatch(ReferenceBatch):
    supports_active_mask = True
    references = {GAME: {"rom_sha1": ROM_SHA1, "states": {STATE: STATE_SHA256}}}
    system = "GameBoy"
    native_module = "stable_retro._gb_cuda"
    ram_base = 0x8000
    ram_size = 24864
    ram_blocks = BLOCKS
    image_shape = (144, 160)

    def __init__(self, game, num_envs, *, mix_audio=True, **kwargs):
        if type(mix_audio) is not bool:
            raise ValueError("mix_audio must be a boolean")
        super().__init__(game, num_envs, **kwargs)
        self._native.mix_audio = mix_audio

    @property
    def mix_audio(self):
        """Whether to generate PCM samples internally, with sound timing kept either way."""
        self._check_open()
        return self._native.mix_audio

    @mix_audio.setter
    def mix_audio(self, enabled):
        self._check_open()
        if type(enabled) is not bool:
            raise ValueError("mix_audio must be a boolean")
        self._native.mix_audio = enabled


def pack_arena(initial, current):
    # Store only changed pages. XOR against the local starting image so an
    # unchanged cartridge byte contributes zero even on a partly changed page.
    delta = np.bitwise_xor(
        np.frombuffer(current, np.uint8),
        np.frombuffer(initial, np.uint8),
    ).reshape(-1, 256)
    changed = delta.any(axis=1)
    return np.packbits(changed).tobytes() + delta[changed].tobytes()


def _changed_pages(encoded, arena_size):
    bitmap_size = arena_size // (256 * 8)
    if not isinstance(encoded, bytes) or len(encoded) < bitmap_size:
        raise ValueError("Invalid Game Boy checkpoint page bitmap")
    bitmap = np.frombuffer(encoded, np.uint8, count=bitmap_size)
    changed = np.unpackbits(bitmap).view(bool)
    if len(encoded) != bitmap_size + 256 * np.count_nonzero(changed):
        raise ValueError("Invalid Game Boy checkpoint page data")
    return changed


def arena_digest(arenas, count, arena_size):
    if not isinstance(arenas, tuple) or len(arenas) != count:
        raise ValueError("Invalid Game Boy checkpoint lane count")
    digest = hashlib.sha256()
    for encoded in arenas:
        _changed_pages(encoded, arena_size)
        digest.update(encoded)
    return digest.hexdigest()


def restore_arenas(initial, arenas):
    base = np.frombuffer(initial, np.uint8).reshape(-1, 256)
    for encoded in arenas:
        changed = _changed_pages(encoded, len(initial))
        delta = np.frombuffer(encoded, np.uint8, offset=len(changed) // 8)
        image = base.copy()
        image[changed] ^= delta.reshape(-1, 256)
        yield image.tobytes()


def restore_history(host, initial, encoded, count):
    """Read a v1 checkpoint written by the experimental input-log backend."""
    records = np.frombuffer(encoded, dtype="<u2").reshape(-1, count)
    for lane in range(count):
        host.memory.write(host.store, initial, 0)
        for value in records[:, lane]:
            mask = int(value)
            if mask == _V1_RESET:
                host.load_start()
                host.step(0)
            elif mask != _V1_SKIP_FRAME:
                host.step(mask)
        yield host.image()
