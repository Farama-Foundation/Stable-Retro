#include <gtest/gtest.h>

#include <algorithm>
#include <iterator>
#include <memory>
#include <vector>

#include "../cores/gpu/nes/build/machine_generated.h"

using fceumm_machine::Machine;

namespace {
std::vector<unsigned char> diagnostic() {
	std::vector<unsigned char> rom(65536 + 16384 + 8192);
	const unsigned char code[] = {
		0x78, 0xa9, 0, 0x8d, 0, 0x20, 0x8d, 1, 0x20,
		0xa9, 1, 0x8d, 0x16, 0x40, 0xa9, 0, 0x8d, 0x16, 0x40,
		0xad, 0x16, 0x40, 0x85, 0, 0xe6, 1, 0x4c, 9, 0x80
	};
	std::copy(std::begin(code), std::end(code), rom.begin() + 65536);
	for (unsigned i = 0; i < 3; ++i) {
		rom[65536 + 16384 - 6 + i * 2] = 0;
		rom[65536 + 16384 - 5 + i * 2] = 0x80;
	}
	return rom;
}
}

TEST(GpuNesHost, IndependentControllersAndHardware) {
	auto rom = diagnostic();
	auto first = std::unique_ptr<Machine>(new Machine());
	auto second = std::unique_ptr<Machine>(new Machine());
	first->configure(rom.data() + 65536, 16384, rom.data() + 65536 + 16384, 0);
	second->configure(rom.data() + 65536, 16384, rom.data() + 65536 + 16384, 0);
	for (unsigned i = 0; i < 5; ++i) {
		first->advance(1);
		second->advance(0);
		ASSERT_EQ(first->fault, 0);
		ASSERT_EQ(second->fault, 0);
		EXPECT_EQ(first->RAM[0], 0x41);
		EXPECT_EQ(second->RAM[0], 0x40);
	}
}

TEST(GpuNesHost, ProgramRomReadsUseMappedBankAndLatchDataBus) {
	for (unsigned prgSize : { 16384u, 32768u }) {
		std::vector<unsigned char> rom(65536 + prgSize + 8192);
		auto* prg = rom.data() + 65536;
		for (unsigned i = 0; i < prgSize; ++i)
			prg[i] = static_cast<unsigned char>(i ^ (i >> 8));

		auto machine = std::unique_ptr<Machine>(new Machine());
		machine->configure(prg, prgSize, prg + prgSize, 0);
		for (unsigned addr = 0x8000; addr <= 0xffff; ++addr) {
			const auto expected = prg[(addr - 0x8000) & (prgSize - 1)];
			machine->X.DB = static_cast<unsigned char>(~expected);
			ASSERT_EQ(machine->x6502_RdMemNorm(addr), expected) << addr;
			ASSERT_EQ(machine->X.DB, expected) << addr;
		}
	}
}

TEST(GpuNesHost, RejectsIncompleteLegacyState) {
	auto rom = diagnostic();
	auto machine = std::unique_ptr<Machine>(new Machine());
	machine->configure(rom.data() + 65536, 16384, rom.data() + 65536 + 16384, 0);
	const unsigned char incomplete[] = { 'F', 'C', 'S', 255, 0, 0, 0, 0, 0x55, 0x26, 0, 0, 0, 0, 0, 0 };
	machine->load_legacy(incomplete, sizeof(incomplete));
	EXPECT_EQ(machine->fault, 10);
}
