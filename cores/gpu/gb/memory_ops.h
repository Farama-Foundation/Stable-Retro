// SPDX-License-Identifier: GPL-2.0-only
// Included by the host and device translations after defining their Memory types.
template<class T>
GB_MEMORY_FN T load(Memory* memory, u64 address) {
	T value;
	memcpy(&value, memory->checked(address, sizeof(T)), sizeof(T));
	return value;
}
template<class T>
GB_MEMORY_FN void store(Memory* memory, u64 address, T value) {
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

GB_MEMORY_FN void memory_copy(Memory* dst, Memory* src, u32 d, u32 s, u32 n) {
	auto out = dst->checked(d, n);
	auto in = src->checked(s, n);
	if (d > s && d - s < n)
		while (n--)
			out[n] = in[n];
	else
		for (u32 i = 0; i < n; ++i)
			out[i] = in[i];
}
GB_MEMORY_FN void memory_fill(Memory* memory, u32 d, u32 value, u32 n) {
	memset(memory->checked(d, n), value, n);
}
#define DIV_U(x, y) ((y) ? (x) / (y) : (instance->fail(3), 0))
#define I32_DIV_S(x, y) (((y) && !((x) == 0x80000000u && (y) == 0xffffffffu)) ? u32(s32(x) / s32(y)) : (instance->fail(3), 0))
