#pragma once
#include "machine.h"
#include <stdexcept>
#include <string>

namespace Atari2600 {
class Reader {
public:
	explicit Reader(const std::string& bytes)
		: bytes_(bytes) {}
	unsigned getByte() {
		if (offset_ >= bytes_.size())
			throw std::invalid_argument("Truncated Stella state");
		return static_cast<unsigned char>(bytes_[offset_++]);
	}
	unsigned getShort() {
		unsigned lo = getByte();
		return lo | (getByte() << 8);
	}
	unsigned getInt() {
		unsigned lo = getShort();
		return lo | (getShort() << 16);
	}
	bool getBool() {
		unsigned b = getByte();
		if (b != 0xfe && b != 1)
			throw std::invalid_argument("Invalid Stella boolean");
		return b == 0xfe;
	}
	void getByteArray(uInt8* out, unsigned size) {
		while (size--)
			*out++ = getByte();
	}
	void tag(const std::string& name) {
		if (getInt() != name.size())
			throw std::invalid_argument("Invalid Stella component: " + name);
		for (char c : name)
			if (getByte() != unsigned(c))
				throw std::invalid_argument("Unexpected Stella component: " + name);
	}

private:
	const std::string& bytes_;
	size_t offset_ = 0;
};

inline bool validBool(const bool& b) {
	unsigned char value;
	static_assert(sizeof(b) == 1, "Unsupported bool representation");
	std::memcpy(&value, &b, 1);
	return value <= 1;
}
inline bool validCheckpoint(const State& s) {
#include "validate_bools.inc"
	if (!validBool(s.held[0]) || !validBool(s.held[1]))
		return false;
	// Public checkpoints are captured at a complete frame boundary. The next
	// frame resets the TIA drawing cursor and cycle origin before execution.
	if (s.front > 1 || s.reflect > 1 || s.fault || s.myExecutionStatus != 1 || s.myFrameYStart != 34 ||
		s.myFrameHeight != 210 || s.myStopDisplayOffset != 262 * 228 || s.myFramePointerOffset != 34 * 160 ||
		s.myMaximumNumberOfScanlines != 290 || s.myFramerate != 59.92f ||
		s.myFramePointerClocks > 320 * 160 || s.mySuppressP0 > 1 || s.mySuppressP1 > 1 ||
		s.myScanlineCountForLastFrame > 291 || s.myClocksToEndOfScanLine < 0 ||
		s.myClocksToEndOfScanLine > 228 || s.myIntervalShift > 10 || s.myPartialFrameFlag ||
		s.myAutoFrameEnabled || s.myTIAPinsDriven || s.myColorLossEnabled)
		return false;
	for (int p : { s.myPOSP0, s.myPOSP1, s.myPOSM0, s.myPOSM1, s.myPOSBL })
		if (p < 0 || p >= 160)
			return false;
	for (int clock :
		{ s.myMotionClockP0, s.myMotionClockP1, s.myMotionClockM0, s.myMotionClockM1, s.myMotionClockBL })
		if (clock < 0 || clock > 15)
			return false;
	for (int pos : { s.myCurrentHMOVEPos, s.myPreviousHMOVEPos })
		if (pos != 0x7fffffff && (pos < -68 || pos >= 160))
			return false;
	for (int axis = 0; axis < 2; ++axis)
		if (s.charge[axis] < 0 || s.charge[axis] >= 3856 || s.repeat[axis] < 0 || s.repeat[axis] > 60)
			return false;
	return true;
}

inline State importState(const std::string& bytes, const std::string& cartridge) {
	Reader in(bytes);
	State s{};
	s.myMaximumNumberOfScanlines = 290;
	s.myFrameYStart = 34;
	s.myFrameHeight = 210;
	s.myFramePointerOffset = s.myFrameYStart * 160;
	s.myStopDisplayOffset = 262 * 228;
	s.myFramerate = 59.92f;
	s.myAllowHMOVEBlanks = true;
	s.myLastAccessWasRead = true;
	s.myINPT4 = s.myINPT5 = 0x80;
	s.charge[0] = s.charge[1] = 2048;
	in.tag("03090100state");
	in.tag(cartridge);
	in.tag("System");
	s.cycles = in.getInt();
	s.bus = in.getByte();
#include "legacy_fields.inc"
	in.tag("TIASound");
	for (int i = 0; i < 6; ++i)
		in.getByte();
	s.soundCycle = in.getInt();
	in.tag(cartridge);
	for (int port = 0; port < 2; ++port) {
		for (int i = 0; i < 4; ++i)
			s.pins[port] |= unsigned(in.getBool()) << i;
		s.fireHigh[port] = in.getBool();
		s.resistance[port][1] = in.getInt();
		s.resistance[port][0] = in.getInt();
	}
	s.switches = in.getByte();
	s.myDisabledObjects = 255;
	return s;
}
}
