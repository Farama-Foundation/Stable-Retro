import hashlib
import io
from pathlib import Path

import stable_retro.data

ROM = Path(__file__).resolve().parent.parent / "roms" / "Palette-Tech-1-Demo.32x"


def _smd(rom):
    # A Super Magic Drive file has a 512 byte header, then each 16 KiB block
    # holds the odd bytes of the ROM followed by the even bytes.
    header = bytes([len(rom) // 0x4000, 3, 0, 0, 0, 0, 0, 0, 0xAA, 0xBB, 6])
    body = b""
    for start in range(0, len(rom), 0x4000):
        block = rom[start : start + 0x4000]
        body += block[1::2] + block[0::2]
    return header.ljust(512, b"\0") + body


def test_groom_rom_deinterleaves_smd():
    rom = ROM.read_bytes()
    assert rom[0x100:0x104] == b"SEGA"

    data, sha = stable_retro.data.groom_rom("demo.smd", io.BytesIO(_smd(rom)))

    assert data == rom
    assert sha == hashlib.sha1(rom).hexdigest()


def test_groom_rom_keeps_plain_rom_named_smd():
    rom = ROM.read_bytes()

    data, sha = stable_retro.data.groom_rom("demo.smd", io.BytesIO(rom))

    assert data == rom
    assert sha == hashlib.sha1(rom).hexdigest()
