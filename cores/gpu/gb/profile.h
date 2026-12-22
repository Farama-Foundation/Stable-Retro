// SPDX-License-Identifier: GPL-2.0-only
#pragma once
#include <cstddef>
#include <cstdint>

namespace GameBoy {
inline bool supportedCartridge(const uint8_t* rom, size_t size) {
	if (size < 32768 || size > 131072 || (rom[0x143] & 0x80) || rom[0x148] > 2)
		return false;
	if (size != (32768u << rom[0x148]))
		return false;
	if (rom[0x147] == 3)
		return rom[0x149] == 2 || rom[0x149] == 3;
	return rom[0x149] == 0 && (rom[0x147] == 1 || (rom[0x147] == 0 && size == 32768));
}

inline unsigned joypad(unsigned buttons) {
	// Stable Retro: B, unused, Select, Start, Up, Down, Left, Right, A.
	return ((buttons >> 8) & 1) | ((buttons & 1) << 1) | (buttons & 12) |
		   ((buttons & 48) << 2) | ((buttons & 64) >> 1) | ((buttons & 128) >> 3);
}
}
