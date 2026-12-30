// SPDX-License-Identifier: GPL-2.0-only
// The single console below lives in a private wasm32 linear memory per lane.
// Its RAM pointers and Gambatte vtables are offsets and table indices.
#include "gambatte.h"
#include "profile.h"
#include <cstdint>
#include <cstring>
#include <ctime>

namespace {
class Joypad : public gambatte::InputGetter {
public:
	unsigned mask = 0;
	unsigned operator()() override { return mask; }
};
gambatte::GB console;
Joypad input;
uint64_t samplesCount, framesCount;
gambatte::video_pixel_t pixels[144 * 160];
gambatte::uint_least32_t sound[2064 * 2];
bool noBootRom(void*, bool, uint8_t*, uint32_t) { return false; }
}

extern "C" {
// setInitState seeds an RTC timestamp even for cartridges without an RTC.
time_t time(time_t* out) {
	if (out)
		*out = 0;
	return 0;
}

int loadCartridge(const uint8_t* rom, unsigned size) {
	if (!GameBoy::supportedCartridge(rom, size))
		return -1;
	console.setBootloaderGetter(noBootRom);
	console.setInputGetter(&input);
	return console.load(rom, size);
}

void frame(unsigned buttons) {
	input.mask = GameBoy::joypad(buttons);
	if (framesCount++ < samplesCount / 35112)
		return;
	long blit;
	do {
		unsigned samples = 2064;
		blit = console.runFor(pixels, 160, sound, samples);
		samplesCount += samples;
	} while (blit == -1);
}

void loadLegacy(const uint8_t* state) { console.loadState(state); }
void resetConsole() { console.reset(); }
unsigned batterySize() { return console.savedata_size(); }
unsigned legacySize() { return console.stateSize(); }
const uint16_t* video() { return pixels; }
}

extern "C" const void* ramBlock(unsigned block) {
	switch (block) {
	case 0:
		return console.vram_ptr();
	case 1:
		return console.savedata_ptr();
	case 2:
		return console.rambank0_ptr();
	case 3:
		return console.rambank1_ptr();
	case 4:
		return console.oamram_ptr();
	case 5:
		return console.zeropage_ptr();
	default:
		return nullptr;
	}
}
