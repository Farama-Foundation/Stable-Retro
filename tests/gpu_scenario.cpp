#include "../src/gpu/scenario.h"
#include "../src/memory.h"

#include <gtest/gtest.h>

#include <cstdint>

using namespace Retro::Gpu;

TEST(GpuScenario, DecodesReferenceMemoryTypes) {
	const uint8_t ram[] = { 255, 0, 1, 2, 3, 0, 1, 2, 3, 4, 5, 0x12, 0x34 };
	const int64_t signedByte[] = { 0, 1, 0, 1 };
	const int64_t bigEndian[] = { 1, 4, 1, 0 };
	const int64_t littleEndian[] = { 1, 4, 0, 0 };
	const int64_t digits[] = { 5, 6, 1, 2 };
	const int64_t packed[] = { 11, 2, 1, 3 };
	EXPECT_EQ(readVariable(ram, signedByte), -1);
	EXPECT_EQ(readVariable(ram, bigEndian), 66051);
	EXPECT_EQ(readVariable(ram, littleEndian), 50462976);
	EXPECT_EQ(readVariable(ram, digits), 12345);
	EXPECT_EQ(readVariable(ram, packed), 1234);
}

TEST(GpuScenario, DecodesAllDecimalNibblesLikeCpu) {
	const Retro::DataType digit("|n1");
	const Retro::DataType packed("|d1");
	const int64_t digitSpec[] = { 0, 1, 0, 2 };
	const int64_t packedSpec[] = { 0, 1, 0, 3 };
	for (unsigned i = 0; i < 256; ++i) {
		const auto byte = static_cast<uint8_t>(i);
		EXPECT_EQ(readVariable(&byte, digitSpec), digit.decode(&byte)) << i;
		EXPECT_EQ(readVariable(&byte, packedSpec), packed.decode(&byte)) << i;
	}
}

TEST(GpuScenario, PreservesDeltaRewardAndTimeSemantics) {
	const int64_t terms[] = { 0, 1, 0, 0, -1, 0, 0, 0 };
	const float weights[] = { 2, 3, -0.25F, 0 };
	const int64_t previous[] = { 10 };
	const int64_t forward[] = { 12 };
	const int64_t backward[] = { 9 };
	const ScenarioProgram program{ nullptr, terms, weights, nullptr, 1, 2, 0 };
	EXPECT_FLOAT_EQ(reward(program, forward, previous), 3.75F);
	EXPECT_FLOAT_EQ(reward(program, backward, previous), -3.25F);
}

TEST(GpuScenario, NestedDoneConditionsUseAllAndAny) {
	const int64_t instructions[] = {
		0,
		0,
		0,
		1,
		1,
		0,
		0,
		1,
		0,
		9,
		0,
		0,
		2,
		0,
		0,
		0,
		0,
		2,
		0,
		2,
		1,
		11,
		0,
		0,
		1,
		0,
		0,
		0,
		0,
		2,
	};
	const ScenarioProgram program{ nullptr, nullptr, nullptr, instructions, 3, 0, 5 };
	const int64_t previous[] = { 0, 3, 10 };
	const int64_t live[] = { 1, 2, 10 };
	const int64_t gameover[] = { 1, 0, 10 };
	const int64_t decreasing[] = { 0, 2, 9 };
	EXPECT_FALSE(done(program, live, previous));
	EXPECT_TRUE(done(program, gameover, previous));
	EXPECT_TRUE(done(program, decreasing, previous));
}
