#pragma once

#include <cstdint>

#ifdef __CUDACC__
#define RETRO_GPU_HD __host__ __device__
#else
#define RETRO_GPU_HD
#endif

namespace Retro {
namespace Gpu {

struct ScenarioProgram {
	const int64_t* variables;
	const int64_t* rewards;
	const float* weights;
	const int64_t* done;
	int variableCount;
	int rewardCount;
	int doneCount;
};

RETRO_GPU_HD inline int64_t readVariable(const uint8_t* ram, const int64_t* spec) {
	int64_t value = 0;
	const int width = static_cast<int>(spec[1]);
	for (int i = 0; i < width; ++i) {
		const uint8_t byte = ram[spec[0] + (spec[2] ? i : width - i - 1)];
		switch (spec[3]) {
		case 2:
			value = value * 10 + (byte & 15) % 10;
			break;
		case 3: {
			const int digits = ((byte >> 4) % 10) * 10 + (byte & 15) % 10;
			value = value * 100 + digits;
			break;
		}
		default:
			value = value * 256 + byte;
			break;
		}
	}
	if (spec[3] == 1 && value >= (int64_t(1) << (8 * width - 1))) {
		value -= int64_t(1) << (8 * width);
	}
	return value;
}

RETRO_GPU_HD inline int64_t operation(int64_t op, int64_t reference, int64_t value) {
	switch (op) {
	case 1:
		return value == reference;
	case 2:
		return value == -reference;
	case 3:
		return value != reference;
	case 4:
		return value < reference;
	case 5:
		return value > reference;
	case 6:
		return value <= reference;
	case 7:
		return value >= reference;
	case 8:
		return value != 0;
	case 9:
		return value == 0;
	case 10:
		return value > 0;
	case 11:
		return value < 0;
	case 12:
		return value < 0 ? -1 : value > 0 ? 1
										  : 0;
	default:
		return value;
	}
}

RETRO_GPU_HD inline int64_t measure(const int64_t* term, const int64_t* values, const int64_t* previous) {
	int64_t value = 1; // Scenario time rewards measure (1, 1), not elapsed frames.
	if (term[0] >= 0) {
		value = values[term[0]];
		if (term[1]) {
			value -= previous[term[0]];
		}
	}
	return operation(term[2], term[3], value);
}

RETRO_GPU_HD inline float reward(const ScenarioProgram& program, const int64_t* values, const int64_t* previous) {
	float result = 0;
	for (int i = 0; i < program.rewardCount; ++i) {
		const float measured = static_cast<float>(measure(program.rewards + static_cast<int64_t>(i) * 4, values, previous));
		const float weight = program.weights[static_cast<int64_t>(i) * 2 + (measured < 0)];
		// The CPU rounds each product before adding it to the running total.
#ifdef __CUDA_ARCH__
		const float term = measured == 0 ? measured : __fmul_rn(measured, weight);
#else
		const float term = measured == 0 ? measured : measured * weight;
#endif
		if (i == 0 && program.rewards[0] == -1) {
			result = term;
		} else {
			result += term;
		}
	}
	return result;
}

RETRO_GPU_HD inline bool done(const ScenarioProgram& program, const int64_t* values, const int64_t* previous) {
	bool stack[128];
	int size = 0;
	for (int i = 0; i < program.doneCount; ++i) {
		const int64_t* instruction = program.done + static_cast<int64_t>(i) * 6;
		if (instruction[0] == 0) {
			stack[size++] = measure(instruction + 1, values, previous) > 0;
		} else {
			const bool all = instruction[0] == 2;
			bool result = all;
			for (int64_t child = 0; child < instruction[5]; ++child) {
				const bool value = stack[--size];
				result = all ? result && value : result || value;
			}
			stack[size++] = result;
		}
	}
	return stack[0];
}

}
}

#undef RETRO_GPU_HD
