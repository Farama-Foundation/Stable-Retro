#include "../cores/gpu/gb/profile.h"
#include <gtest/gtest.h>
#include <vector>

TEST(GambatteProfile, CartridgeHardwareAndDeclaredLength) {
	std::vector<uint8_t> rom(131072);
	EXPECT_FALSE(GameBoy::supportedCartridge(rom.data(), 0));
	EXPECT_TRUE(GameBoy::supportedCartridge(rom.data(), 32768));
	EXPECT_FALSE(GameBoy::supportedCartridge(rom.data(), rom.size()));
	rom[0x147] = 1;
	rom[0x148] = 2;
	EXPECT_TRUE(GameBoy::supportedCartridge(rom.data(), rom.size()));
	rom[0x143] = 0x80;
	EXPECT_FALSE(GameBoy::supportedCartridge(rom.data(), rom.size()));
	rom[0x143] = 0;
	rom[0x149] = 1;
	EXPECT_FALSE(GameBoy::supportedCartridge(rom.data(), rom.size()));
	rom[0x149] = 0;
	rom[0x147] = 3;
	rom[0x149] = 3;
	EXPECT_TRUE(GameBoy::supportedCartridge(rom.data(), rom.size()));
	rom[0x149] = 4;
	EXPECT_FALSE(GameBoy::supportedCartridge(rom.data(), rom.size()));
	rom[0x147] = 0x13;
	EXPECT_FALSE(GameBoy::supportedCartridge(rom.data(), rom.size()));
}

TEST(GambatteProfile, StableRetroJoypadBits) {
	const unsigned expected[] = { 2, 0, 4, 8, 64, 128, 32, 16, 1 };
	for (unsigned i = 0; i < 9; ++i)
		EXPECT_EQ(expected[i], GameBoy::joypad(1u << i));
	EXPECT_EQ(255u, GameBoy::joypad(511));
}
