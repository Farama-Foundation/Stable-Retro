#pragma once

#include <cstdint>
#include <cstring>
#include <cstdlib>

#ifdef __CUDACC__
#define GENESIS_HD __host__ __device__ __noinline__
#else
#define GENESIS_HD
#endif

// Feasibility-only bus. Unsupported hardware is a fault, never a fake register.
struct CpuBus {
	const std::uint8_t* rom;
	std::uint32_t rom_size;
	std::uint8_t* ram;
	std::uint32_t fault;
	std::uint32_t fault_address;

	GENESIS_HD std::uint8_t read8(std::uint32_t address) {
		address &= 0xffffff;
		if (address < rom_size) {
			return rom[address];
		}
		if (address >= 0xe00000) {
			return ram[address & 0xffff];
		}
		if (!fault) {
			fault = 1;
			fault_address = address;
		}
		return 0;
	}

	GENESIS_HD std::uint16_t read16(std::uint32_t address) {
		if (address & 1) {
			if (!fault) {
				fault = 2;
				fault_address = address;
			}
			return 0;
		}
		return (std::uint16_t(read8(address)) << 8) | read8(address + 1);
	}

	GENESIS_HD std::uint32_t read32(std::uint32_t address) {
		return (std::uint32_t(read16(address)) << 16) | read16(address + 2);
	}

	GENESIS_HD void write8(std::uint32_t address, std::uint32_t value) {
		address &= 0xffffff;
		if (address >= 0xe00000) {
			ram[address & 0xffff] = value;
		} else if (!fault) {
			fault = 1;
			fault_address = address;
		}
	}

	GENESIS_HD void write16(std::uint32_t address, std::uint32_t value) {
		if (address & 1) {
			if (!fault) {
				fault = 2;
				fault_address = address;
			}
			return;
		}
		write8(address, value >> 8);
		write8(address + 1, value);
	}

	GENESIS_HD void write32(std::uint32_t address, std::uint32_t value) {
		write16(address, value >> 16);
		write16(address + 2, value);
	}

	GENESIS_HD std::uint8_t read_z80(std::uint32_t address) {
		if (address < 0x4000) {
			return ram[address & 0x1fff];
		}
		if (!fault) {
			fault = 1;
			fault_address = address;
		}
		return 0;
	}

	GENESIS_HD void write_z80(std::uint32_t address, std::uint8_t value) {
		if (address < 0x4000) {
			ram[address & 0x1fff] = value;
		} else if (!fault) {
			fault = 1;
			fault_address = address;
		}
	}
};
