#include "gtest/gtest.h"
#include "gmock/gmock.h"

#include "coreinfo.h"
#include "emulator.h"

#include <sstream>
#include <fstream>
#include <limits>

using namespace std;
using namespace ::testing;

struct EmulatorTestParam {
	string system;
	string rom;
};

class EmulatorTest : public TestWithParam<EmulatorTestParam> {
public:
	virtual void SetUp() override;
};

struct EmulatorTestParamName {
	string operator()(const TestParamInfo<EmulatorTestParam>& info) const {
		return info.param.system;
	}
};

void EmulatorTest::SetUp() {
	for (const string& core : { "fceumm", "gambatte", "genesis_plus_gx", "mednafen_pce_fast", "mgba", "snes9x", "stella", "picodrive" }) {
		ifstream in("../stable_retro/cores/" + core + ".json");
		ostringstream out;
		Retro::corePath("../stable_retro/cores");
		while (!in.eof()) {
			string line;
			in >> line;
			out << line;
		}
		Retro::loadCoreInfo(out.str().c_str());
	}
}

namespace Retro {

TEST_F(EmulatorTest, Create) {
	{
		Emulator e;
		EXPECT_FALSE(e.loadRom(""));
	}
	{
		Emulator f;
		EXPECT_FALSE(f.loadRom(""));
	}
}

TEST_F(EmulatorTest, QuakeCoreInfo) {
	ifstream in("../cores/tyrquake.json");
	ostringstream out;
	out << in.rdbuf();
	ASSERT_TRUE(loadCoreInfo(out.str()));

	EXPECT_EQ(coreForRom("id1/pak0.pak"), "Quake");
	EXPECT_EQ(libForCore("Quake"), "tyrquake");
	EXPECT_THAT(buttons("Quake"), Contains("FIRE"));
}

TEST_P(EmulatorTest, Load) {
	const auto& param = GetParam();
	Emulator e;
	ASSERT_TRUE(e.loadRom("roms/" + param.rom));
	EXPECT_EQ(e.core(), param.system);
	e.run();
}

TEST_P(EmulatorTest, AutoUnload) {
	const auto& param = GetParam();
	{
		Emulator e;
		ASSERT_TRUE(e.loadRom("roms/" + param.rom));
		e.run();
	}
	{
		Emulator e;
		ASSERT_TRUE(e.loadRom("roms/" + param.rom));
	}
}

TEST_P(EmulatorTest, Unload) {
	const auto& param = GetParam();
	Emulator e;
	ASSERT_TRUE(e.loadRom("roms/" + param.rom));
	e.run();
	e.unloadRom();
	e.unloadCore();
}

TEST_P(EmulatorTest, UnloadOrder) {
	const auto& param = GetParam();
	Emulator e;
	ASSERT_TRUE(e.loadRom("roms/" + param.rom));
	e.run();
	e.unloadCore();
	e.unloadRom();
}

TEST_P(EmulatorTest, Output) {
	const auto& param = GetParam();
	Emulator e;
	ASSERT_TRUE(e.loadRom("roms/" + param.rom));
	e.run();

	EXPECT_GT(e.getImageHeight(), 0);
	EXPECT_GT(e.getImageWidth(), 0);
	EXPECT_GT(e.getImagePitch(), 0);
	EXPECT_GT(e.getImageDepth(), 0);
	EXPECT_THAT(e.getImageData(), NotNull());

	e.run();
	e.run();
	EXPECT_GT(e.getAudioSamples(), 0);
	EXPECT_THAT(e.getAudioData(), NotNull());
}

TEST_P(EmulatorTest, States) {
	const auto& param = GetParam();
	Emulator e;
	ASSERT_TRUE(e.loadRom("roms/" + param.rom));
	EXPECT_GT(e.serializeSize(), 0);

	ASSERT_NO_THROW(e.unserialize(static_cast<const void*>(""), 0));
	ASSERT_NO_THROW(e.unserialize(NULL, 0));
	EXPECT_FALSE(e.unserialize(static_cast<const void*>(""), 0));

	vector<uint8_t> v;
	e.run();
	v.resize(e.serializeSize());
	EXPECT_TRUE(e.serialize(v.data(), v.size()));
	EXPECT_TRUE(e.unserialize(v.data(), v.size()));
	e.run();
}

vector<EmulatorTestParam> s_systems{
	{ "Nes", "Dr88-FamiconIntro.nes" },
	{ "Snes", "Anthrox-SineDotDemo.sfc" },
	{ "Genesis", "Dekadence-Dekadrive.md" },
	{ "Atari2600", "automaton.a26" },
	{ "GameBoy", "dox-fire.gb" },
	{ "GbAdvance", "Vantage-LostMarbles.gba" },
	{ "PCEngine", "chrisc-512_Colours.pce" },
	{ "GameGear", "benryves-SegaTween.gg" },
	{ "Sms", "blind-happy10.sms" },
	{ "32x", "Palette-Tech-1-Demo.32x" },
};

INSTANTIATE_TEST_CASE_P(EmulatorCore, EmulatorTest, ValuesIn(s_systems), EmulatorTestParamName());

TEST_F(EmulatorTest, HotSwap) {
	Emulator e;
	for (const auto& system : s_systems) {
		ASSERT_TRUE(e.loadRom("roms/" + system.rom));
		ASSERT_EQ(e.core(), system.system);
		e.run();
		e.unloadCore();
	}
}

TEST_F(EmulatorTest, AnalogSticks) {
	Emulator e;
	auto axis = [](unsigned port, unsigned stick, unsigned id) {
		return Emulator::inputState(port, RETRO_DEVICE_ANALOG, stick, id);
	};
	EXPECT_EQ(axis(0, 0, 0), 0);
	ASSERT_TRUE(e.loadRom("roms/Dekadence-Dekadrive.md"));
	EXPECT_EQ(axis(0, 0, 0), 0);
	e.setKey(0, 1, true);
	e.setAnalogStick(0, RETRO_DEVICE_INDEX_ANALOG_LEFT, 0.5, -0.25);
	e.setAnalogStick(0, RETRO_DEVICE_INDEX_ANALOG_RIGHT, -1, 1);
	e.setAnalogStick(3, 0, -1, -1);
	e.run();
	EXPECT_EQ(axis(0, 0, RETRO_DEVICE_ID_ANALOG_X), 16384);
	EXPECT_EQ(axis(0, 0, RETRO_DEVICE_ID_ANALOG_Y), -8192);
	EXPECT_EQ(axis(0, 1, 0), -32767);
	EXPECT_EQ(axis(0, 1, 1), 32767);
	EXPECT_EQ(axis(3, 0, 0), -32767);
	EXPECT_EQ(axis(3, 0, 1), -32767);
	EXPECT_EQ(axis(3, 1, 0), 0);
	EXPECT_EQ(axis(1, 0, 0), 0);
	EXPECT_EQ(axis(MAX_PLAYERS, 0, 0), 0);
	EXPECT_EQ(axis(0, 2, 0), 0);
	EXPECT_EQ(axis(0, 0, 2), 0);
	EXPECT_EQ(Emulator::inputState(0, RETRO_DEVICE_JOYPAD, 0, RETRO_DEVICE_ID_JOYPAD_MASK), 2);

	EXPECT_THROW(e.setAnalogStick(MAX_PLAYERS, 0, 0, 0), std::out_of_range);
	EXPECT_THROW(e.setAnalogStick(0, 2, 0, 0), std::out_of_range);
	EXPECT_THROW(e.setAnalogStick(0, 0, 1.1, 0), std::invalid_argument);
	EXPECT_THROW(e.setAnalogStick(0, 0, 0, std::numeric_limits<double>::quiet_NaN()), std::invalid_argument);
	EXPECT_EQ(axis(0, 0, 0), 16384);
	e.reset();
	EXPECT_EQ(axis(0, 0, 0), 0);
	EXPECT_EQ(axis(0, 1, 1), 0);
	EXPECT_EQ(axis(3, 0, 0), 0);
	e.setAnalogStick(0, 0, 1, 1);
	e.unloadRom();
	EXPECT_EQ(axis(0, 0, 0), 0);
}

TEST_F(EmulatorTest, ControllerInputBoundsAndBitmasks) {
	Emulator e;
	EXPECT_EQ(Emulator::inputState(0, RETRO_DEVICE_JOYPAD, 0, 0), 0);
	EXPECT_THROW(e.setControllerPortDevice(0, RETRO_DEVICE_JOYPAD), std::runtime_error);
	ASSERT_TRUE(e.loadRom("roms/Dekadence-Dekadrive.md"));
	e.setControllerPortDevice(0, 1025);
	for (int port = 0; port < MAX_PLAYERS; ++port) {
		EXPECT_EQ(Emulator::inputState(port, RETRO_DEVICE_JOYPAD, 0, RETRO_DEVICE_ID_JOYPAD_MASK), 0);
		e.setKey(port, port, true);
		EXPECT_EQ(Emulator::inputState(port, RETRO_DEVICE_JOYPAD, 0, port), 1);
		EXPECT_EQ(Emulator::inputState(port, RETRO_DEVICE_JOYPAD, 0, RETRO_DEVICE_ID_JOYPAD_MASK), 1 << port);
	}
	e.setKey(3, 15, true);
	EXPECT_EQ(static_cast<uint16_t>(Emulator::inputState(3, RETRO_DEVICE_JOYPAD, 0, RETRO_DEVICE_ID_JOYPAD_MASK)), 0x8008);
	EXPECT_EQ(Emulator::inputState(4, RETRO_DEVICE_JOYPAD, 0, 0), 0);
	EXPECT_EQ(Emulator::inputState(0, RETRO_DEVICE_JOYPAD, 0, 16), 0);
	EXPECT_EQ(Emulator::inputState(0, RETRO_DEVICE_MOUSE, 0, 0), 0);
	EXPECT_EQ(Emulator::inputState(0, RETRO_DEVICE_JOYPAD, 1, 0), 0);
	EXPECT_THROW(e.setKey(-1, 0, true), std::out_of_range);
	EXPECT_THROW(e.getKey(0, 16), std::out_of_range);
	EXPECT_THROW(e.setControllerPortDevice(2, 1025), std::out_of_range);
	EXPECT_THROW(e.setControllerPortDevice(0, 9999), std::invalid_argument);
	e.reset();
	EXPECT_EQ(Emulator::inputState(3, RETRO_DEVICE_JOYPAD, 0, RETRO_DEVICE_ID_JOYPAD_MASK), 0);
	EXPECT_EQ(e.controllerDevices()[0].count(1025), 1);
	e.run();
	e.unloadCore();
	EXPECT_TRUE(e.controllerDevices().empty());
	EXPECT_EQ(Emulator::inputState(0, RETRO_DEVICE_JOYPAD, 0, 0), 0);
}

}
