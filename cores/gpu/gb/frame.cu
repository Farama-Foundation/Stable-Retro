// SPDX-License-Identifier: GPL-2.0-only
#include <cuda_runtime.h>
#include <cstdint>
#include <cstring>
#include "device.h"

namespace GambatteCuda {
using u8 = uint8_t;
using s8 = int8_t;
using u16 = uint16_t;
using s16 = int16_t;
using u32 = uint32_t;
using s32 = int32_t;
using u64 = uint64_t;
using s64 = int64_t;

struct Memory {
	u8* data;
	u8* fault;
	__device__ void fail(u8 code) {
		*fault = code;
		asm volatile("exit;");
	}
	__device__ u8* checked(u64 address, u32 length) {
		if (address + length > arenaBytes)
			fail(1);
		return data + address;
	}
};

struct w2c_gb {
	Memory w2c_memory;
	u32 w2c_0x5F_stack_pointer;
	bool mix_audio;
	__device__ void fail(u8 code) { w2c_memory.fail(code); }
};

template<class T>
__device__ T load(Memory* memory, u64 address) {
	T value;
	memcpy(&value, memory->checked(address, sizeof(T)), sizeof(T));
	return value;
}
template<class T>
__device__ void store(Memory* memory, u64 address, T value) {
	memcpy(memory->checked(address, sizeof(T)), &value, sizeof(T));
}

#define i32_load load<u32>
#define i32_load16_u load<u16>
#define i32_load8_u load<u8>
#define i32_load8_s load<s8>
#define i64_load load<u64>
#define i64_load32_u load<u32>
#define i32_store store<u32>
#define i32_store16 store<u16>
#define i32_store8 store<u8>
#define i64_store store<u64>

__device__ void memory_copy(Memory* dst, Memory* src, u32 d, u32 s, u32 n) {
	auto out = dst->checked(d, n);
	auto in = src->checked(s, n);
	if (d > s && d - s < n)
		while (n--)
			out[n] = in[n];
	else
		for (u32 i = 0; i < n; ++i)
			out[i] = in[i];
}
__device__ void memory_fill(Memory* memory, u32 d, u32 value, u32 n) {
	memset(memory->checked(d, n), value, n);
}
#define DIV_U(x, y) ((y) ? (x) / (y) : (instance->fail(3), 0))
#define I32_DIV_S(x, y) (((y) && !((x) == 0x80000000u && (y) == 0xffffffffu)) ? u32(s32(x) / s32(y)) : (instance->fail(3), 0))
#define UNREACHABLE instance->fail(4)
#define FUNC_PROLOGUE
#define FUNC_EPILOGUE

// Offsets from the pinned wasm32 PSG::fillBuffer lowering. Retain the
// running mix sum and sample count while omitting writes to the PCM buffer.
__device__ u32 discard_audio_output(w2c_gb* instance, u32 psg) {
	auto* memory = &instance->w2c_memory;
	const u32 buffer = i32_load(memory, u64(psg) + 380);
	const u32 samples = i32_load(memory, u64(psg) + 384);
	if (samples > arenaBytes / sizeof(u32) || buffer % alignof(u32))
		instance->fail(1);
	const auto* deltas = reinterpret_cast<const u32*>(memory->checked(buffer, samples * sizeof(u32)));
	u32 a = i32_load(memory, u64(psg) + 396), b = 0, c = 0, d = 0;
	u32 i = 0;
	for (; i + 4 <= samples; i += 4) {
		a += deltas[i];
		b += deltas[i + 1];
		c += deltas[i + 2];
		d += deltas[i + 3];
	}
	for (; i < samples; ++i)
		a += deltas[i];
	i32_store(memory, u64(psg) + 396, a + b + c + d);
	return samples;
}

#include "frame.inc"

__global__ void advance(u8* arenas, u32 stack, const u16* actions, const u8* selected, u8* faults, unsigned n, bool mixAudio) {
	unsigned i = blockDim.x * blockIdx.x + threadIdx.x;
	if (i >= n || (selected && !selected[i]) || (!selected && actions[i] == skipFrame) || faults[i])
		return;
	w2c_gb instance{ { arenas + size_t(i) * arenaBytes, faults + i }, stack, mixAudio };
	const u32 b = selected ? 0 : actions[i];
	w2c_gb_frame(&instance, b);
	if (instance.w2c_0x5F_stack_pointer != stack)
		instance.fail(5);
}

void launchFrame(unsigned width, unsigned count, uint8_t* arenas, unsigned stack,
	const uint16_t* actions, const uint8_t* selected, uint8_t* faults, bool mixAudio) {
	advance<<<(count + width - 1) / width, width>>>(arenas, stack, actions, selected, faults, count, mixAudio);
}
}
