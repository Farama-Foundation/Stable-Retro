// Batched adaptation of Stella 3.9. See cores/atari2600/stella/license.txt.
#pragma once

#include <cassert>
#include <cstdint>
#include <cstring>

namespace Atari2600 {
using uInt8 = uint8_t;
using uInt16 = uint16_t;
using uInt32 = uint32_t;
using Int8 = int8_t;
using Int16 = int16_t;
using Int32 = int32_t;
#include "tia_enums.inc"

struct Tables {
#include "tables.inc"
};

struct State {
#include "state_fields.inc"
	uInt32 cycles;
	uInt8 bus, switches, pins[2], fireHigh[2], front, reflect, fault;
	Int32 resistance[2][2], charge[2], lastCharge[2], repeat[2], soundCycle;
	bool held[2];
	uInt8 pixels[2][320 * 160];
};

#ifdef __CUDACC__
#define ATARI_FN __host__ __device__
#define ATARI_BUS_FN ATARI_FN __noinline__
#else
#define ATARI_FN
#define ATARI_BUS_FN ATARI_FN
#endif

enum class Controller { Paddles,
	Joystick };

struct Machine {
	State& s;
	const Tables& t;
	const uInt8* rom;
	unsigned romMask;
	Controller controller;
	bool raster = true;

	enum { TimerBit = 128,
		PA7Bit = 64,
		HBLANK = 68,
		FatalErrorBit = 2 };
	ATARI_FN void incrementCycles(unsigned n) { s.cycles += n; }
	ATARI_FN void resetCycles() {
		s.myCyclesWhenTimerSet -= s.cycles;
		tiaCyclesReset();
		s.cycles = 0;
	}
	ATARI_FN unsigned scanlines() const { return (s.cycles * 3 - s.myClockWhenFrameStarted) / 228; }
	ATARI_FN int timerClocks() const { return s.myTimer - (s.cycles - s.myCyclesWhenTimerSet); }
	ATARI_FN void stop() { s.myExecutionStatus |= 1; }
	ATARI_BUS_FN uInt8 peek(uInt16 addr, int) {
		++s.cycles;
		const uInt8 value =
			addr & 0x1000 ? rom[addr & romMask] : (addr & 0x80 ? riotPeek(addr) : tiaPeek(addr));
		s.myLastAccessWasRead = true;
		return s.bus = value;
	}
	ATARI_BUS_FN void poke(uInt16 addr, uInt8 value) {
		++s.cycles;
		if (!(addr & 0x1000)) {
			if (addr & 0x80)
				riotPoke(addr, value);
			else
				tiaPoke(addr, value);
		}
		s.bus = value;
		s.myLastAccessWasRead = false;
	}
	ATARI_FN void executeFrame() {
		s.myExecutionStatus &= FatalErrorBit;
		for (unsigned i = 0; !s.myExecutionStatus && i < 25000; ++i) {
			uInt16 operandAddress = 0, intermediateAddress = 0;
			uInt8 operand = 0;
			s.IR = peek(s.PC++, 0);
			switch (s.IR) {
#define DISASM_CODE 0
#define DISASM_DATA 0
#define DISASM_NONE 0
#include "opcodes.inc"
			default:
				s.myExecutionStatus |= FatalErrorBit;
			}
		}
		if (s.myExecutionStatus != 1)
			s.fault = 1;
	}
#define CLAMP_POS(reg) \
	if ((reg) < 0) {   \
		(reg) += 160;  \
	}                  \
	(reg) %= 160;
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#include "execution.inc"
#undef MIN
#undef CLAMP_POS

	ATARI_FN void frame(unsigned action) {
		s.switches = (s.switches | 3) & ~((action >> 1 & 2) | (action >> 3 & 1));
		if (controller == Controller::Joystick) {
			s.pins[0] = (~(action >> 4)) & 15;
			s.fireHigh[0] = !(action & 1);
			update();
			return;
		}
		// The two paddles share the left port. For PADDLES_IAXDR with
		// SwapPaddles, the first input axis controls pin five.
		for (int axis = 0; axis < 2; ++axis) {
			int& charge = s.charge[axis];
			int& repeat = s.repeat[axis];
			if (s.held[axis] && ++repeat > 5)
				repeat = 60;
			unsigned pair = (action >> (4 + 2 * axis)) & 3;
			s.held[axis] = pair != 0;
			if ((pair & 1) && charge > repeat)
				charge -= repeat;
			if ((pair & 2) && charge + repeat < 3856)
				charge += repeat;
			if (charge != s.lastCharge[axis])
				s.resistance[0][1 - axis] = int(1400000 * (charge / 4096.0f));
			s.lastCharge[axis] = charge;
		}
		s.pins[0] = (action & 1) ? 11 : 15;

		update();
	}
};
#undef ATARI_BUS_FN
#undef ATARI_FN
}
