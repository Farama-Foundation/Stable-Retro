#include "legacy_state.h"
#include "coreinfo.h"
#include "emulator.h"
#include <fstream>
#include <iterator>
#include <vector>
#include <gtest/gtest.h>

using namespace Atari2600;

TEST(StellaImport, ReadsLittleEndianAndRejectsTruncatedInput) {
	const std::string bytes("\x01\x23\x45\x67\xfe\x01\xff", 7);
	Reader reader(bytes);
	EXPECT_EQ(0x67452301u, reader.getInt());
	EXPECT_TRUE(reader.getBool());
	EXPECT_FALSE(reader.getBool());
	EXPECT_THROW(reader.getBool(), std::invalid_argument);
	EXPECT_THROW(reader.getByte(), std::invalid_argument);
	EXPECT_THROW(importState(bytes, "Cartridge2K"), std::invalid_argument);
}

TEST(StellaTables, SpriteCoordinatesAndColorPriority) {
	Tables tables{};
	tables.computeAllTables();
	tables.buildPriority();
	for (unsigned x = 0; x < 160; ++x) {
		EXPECT_NE(0u, tables.PFMask[0][x]);
		EXPECT_EQ(tables.PFMask[0][x % 80], tables.PFMask[0][x]);
		EXPECT_EQ(tables.PFMask[0][x < 80 ? x : 159 - x], tables.PFMask[1][x]);
	}
	for (const auto& side : tables.priority)
		for (const auto color : side)
			ASSERT_LT(color, 8);
}

TEST(StellaMachine, FourKiBCartridgeMapsTheUpperHalf) {
	State state{};
	Tables tables{};
	std::vector<uint8_t> rom(4096);
	rom[0x123] = 0xa5;
	rom[0x923] = 0x5a;
	Machine machine{ state, tables, rom.data(), 0xfff, Controller::Joystick };
	EXPECT_EQ(0xa5, machine.peek(0x1123, 0));
	EXPECT_EQ(0x5a, machine.peek(0xf923, 0));
}

// Automaton ships with the CPU suite. It exercises the adapted interpreter
// and TIA without a commercial ROM or a public cartridge profile.
TEST(StellaMachine, BundledAutomatonNeutralFrames) {
	std::ifstream manifest("../cores/atari2600.json");
	ASSERT_TRUE(manifest.good());
	const std::string info{ std::istreambuf_iterator<char>(manifest), {} };
	Retro::corePath("../stable_retro/cores");
	Retro::loadCoreInfo(info.c_str());
	const std::string path = "roms/automaton.a26";
	std::ifstream file(path, std::ios::binary);
	const std::vector<uint8_t> rom{ std::istreambuf_iterator<char>(file), {} };
	ASSERT_EQ(2048u, rom.size());
	Retro::Emulator cpu;
	ASSERT_TRUE(cpu.loadRom(path));
	for (int frame = 0; frame < 60; ++frame)
		cpu.run();
	std::string snapshot(cpu.serializeSize(), '\0');
	ASSERT_TRUE(cpu.serialize(&snapshot[0], snapshot.size()));
	ASSERT_TRUE(cpu.unserialize(snapshot.data(), snapshot.size()));
	State state = importState(snapshot, "Cartridge2K");
	Tables tables{};
	tables.computeAllTables();
	tables.buildPriority();
	Machine machine{ state, tables, rom.data(), 0x7ff, Controller::Paddles };
	for (int frame = 0; frame < 120; ++frame) {
		cpu.run();
		machine.frame(0);
		ASSERT_FALSE(state.fault) << frame;
		ASSERT_TRUE(cpu.serialize(&snapshot[0], snapshot.size()));
		const State reference = importState(snapshot, "Cartridge2K");
		ASSERT_EQ(0, std::memcmp(reference.myRAM, state.myRAM, sizeof(state.myRAM))) << frame;
		ASSERT_EQ(reference.PC, state.PC) << frame;
	}
}
