// SPDX-License-Identifier: GPL-2.0-only
#pragma once
#include <cstdint>

namespace GambatteCuda {
constexpr unsigned arenaBytes = 1 << 20;
void launchFrame(unsigned width, unsigned count, uint8_t* arenas, unsigned stack,
	const uint16_t* actions, const uint8_t* selected, uint8_t* faults);
}
