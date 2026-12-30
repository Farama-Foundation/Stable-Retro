#pragma once

// Checkpoints encode device pointers as region offsets and callbacks as IDs.
// No host/device address is exposed in the named arrays returned to Python.
struct SnapshotCodec {
	bool encode;
	genesis_machine::Machine* origin;
	unsigned char* rom;
	unsigned char* pixels;
	unsigned errors = 0;

	template<typename T> __device__ void pointer(T*& value) {
		std::uint64_t bits = reinterpret_cast<std::uintptr_t>(value);
		if (encode) {
			if (!value) return;
			std::uint64_t encoded = region(bits, origin, sizeof(*origin), 1);
			if (!encoded) encoded = region(bits, rom, 10485760, 2);
			if (!encoded) encoded = region(bits, pixels, 640 * 313, 3);
			for (unsigned i = 0; !encoded && i < genesis_machine::snapshot_table_count; ++i) {
				std::size_t size;
				const void* base = genesis_machine::snapshot_table(i, size);
				encoded = region(bits, base, size, 4);
				if (encoded) encoded |= std::uint64_t(i) << 32;
			}
			if (!encoded) ++errors;
			value = reinterpret_cast<T*>(encoded);
			return;
		}
		if (!bits) { value = nullptr; return; }
		const unsigned kind = bits >> 60;
		const unsigned id = (bits >> 32) & 0x0fffffff;
		const std::uint32_t offset = bits;
		const void* base = nullptr;
		std::size_t size = 0;
		switch (kind) {
		case 1: base = origin; size = sizeof(*origin); break;
		case 2: base = rom; size = 10485760; break;
		case 3: base = pixels; size = 640 * 313; break;
		case 4: base = genesis_machine::snapshot_table(id, size); break;
		}
		if (!base || offset >= size || (kind != 4 && id)) {
			++errors;
			value = nullptr;
		} else {
			value = reinterpret_cast<T*>(reinterpret_cast<std::uintptr_t>(base) + offset);
		}
	}

	template<typename R, typename... A>
	__device__ void bound(genesis_machine::Bound<R, A...>& value) {
		unsigned id = 0;
		if (encode) {
			id = genesis_machine::encode_callback(value);
			if (id == ~0U || (id && value.owner != origin)) ++errors;
			memset(&value, 0, sizeof(value));
			memcpy(&value.function, &id, sizeof(id));
		} else {
			memcpy(&id, &value.function, sizeof(id));
			const auto* bytes = reinterpret_cast<const unsigned char*>(&value.function);
			for (std::size_t i = sizeof(id); i < sizeof(value.function); ++i)
				if (bytes[i]) ++errors;
			if (value.owner) ++errors;
			if (!genesis_machine::decode_callback(value, id, origin)) ++errors;
		}
	}

	__device__ std::uint64_t region(std::uint64_t value, const void* pointer,
	                               std::size_t size, unsigned kind) {
		const auto base = reinterpret_cast<std::uintptr_t>(pointer);
		if (value < base || value - base >= size) return 0;
		return (std::uint64_t(kind) << 60) | (value - base);
	}
};

__global__ void code_snapshot(genesis_machine::Machine* values,
                             genesis_machine::Machine* origins,
                             unsigned char* rom, unsigned char* pixels,
                             unsigned* errors, unsigned count, bool encode) {
	unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
	if (i >= count) return;
	SnapshotCodec codec{encode, origins + i, rom, pixels + std::size_t(i) * 640 * 313};
	genesis_machine::visit_snapshot_pointers(values[i], codec);
	if (values[i].address_error_pending) ++codec.errors;
	errors[i] = codec.errors;
}
