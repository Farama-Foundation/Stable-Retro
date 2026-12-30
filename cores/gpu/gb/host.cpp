// SPDX-License-Identifier: GPL-2.0-only
#include <pybind11/pybind11.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

#include "device.h"
#include "profile.h"

namespace py = pybind11;
namespace GambatteCuda {
namespace {
using u8 = uint8_t;
using s8 = int8_t;
using u16 = uint16_t;
using s16 = int16_t;
using u32 = uint32_t;
using s32 = int32_t;
using u64 = uint64_t;
using s64 = int64_t;
using f64 = double;

struct Memory {
	std::array<u8, arenaBytes> data{};
	static constexpr u32 pages = arenaBytes / 65536;

	u8* checked(u64 offset, u32 count) {
		if (offset > arenaBytes || count > arenaBytes - offset)
			throw std::out_of_range("Game Boy host memory access outside arena");
		return data.data() + offset;
	}
};

#include "host_initial.inc"

struct w2c_gb : HostGlobals {
	Memory w2c_memory;
	[[noreturn]] static void fail(unsigned code) {
		throw std::runtime_error("Game Boy host emulation fault: " + std::to_string(code));
	}
	unsigned depth = 0;
};

// Bound the translated call stack, including indirect calls from a saved arena.
struct CallDepth {
	unsigned& depth;
	explicit CallDepth(unsigned& current) : depth(current) {
		if (depth >= 500)
			w2c_gb::fail(5);
		++depth;
	}
	~CallDepth() { --depth; }
};

#define GB_MEMORY_FN inline
#include "memory_ops.h"
#define i64_load8_s load<s8>
#define i64_load8_u load<u8>
#define i64_load16_s load<s16>
#define i64_load16_u load<u16>
#define i64_load32_s load<s32>
#define i64_store8 store<u8>
#define i64_store32 store<u32>
#define f64_load load<f64>
#define f64_store store<f64>
#define REM_U(x, y) ((y) ? (x) % (y) : (instance->fail(3), 0))
#define UNREACHABLE instance->fail(4)
#define FUNC_PROLOGUE CallDepth call(instance->depth)
#define FUNC_EPILOGUE

u32 I32_CLZ(u32 x) { return x ? __builtin_clz(x) : 32; }
u32 I32_CTZ(u32 x) { return x ? __builtin_ctz(x) : 32; }
u32 I32_ROTL(u32 x, u32 n) { return (x << (n & 31)) | (x >> ((0u - n) & 31)); }
u32 I32_TRUNC_S_F64(f64 x) {
	if (!(x > -2147483649.0 && x < 2147483648.0))
		w2c_gb::fail(3);
	return static_cast<u32>(static_cast<s32>(x));
}
u32 I32_TRUNC_U_F64(f64 x) {
	if (!(x > -1.0 && x < 4294967296.0))
		w2c_gb::fail(3);
	return static_cast<u32>(x);
}
f64 f64_reinterpret_i64(u64 bits) {
	f64 number;
	memcpy(&number, &bits, sizeof(number));
	return number;
}
u64 i64_reinterpret_f64(f64 number) {
	u64 bits;
	memcpy(&bits, &number, sizeof(bits));
	return bits;
}
f64 wasm_fabs(f64 number) { return std::fabs(number); }
// The pinned module declares equal initial and maximum sizes.
u32 wasm_rt_grow_memory(Memory*, u32 delta) { return delta ? UINT32_MAX : Memory::pages; }
[[noreturn]] u32 unsupportedIO() { throw std::runtime_error("DMG console attempted host I/O"); }
#define w2c_wasi__snapshot__preview1_fd_close(...) unsupportedIO()
#define w2c_wasi__snapshot__preview1_fd_fdstat_get(...) unsupportedIO()
#define w2c_wasi__snapshot__preview1_fd_seek(...) unsupportedIO()
#define w2c_wasi__snapshot__preview1_fd_write(...) unsupportedIO()

#include "host.inc"

class Host {
	w2c_gb instance;
	u32 legacy = 0, batteryOffset, batteryLength;

	u32 copyBuffer(const py::bytes& bytes) {
		const auto size = py::len(bytes);
		if (size > arenaBytes)
			throw py::value_error("Game Boy host buffer exceeds arena");
		const u32 offset = w2c_gb_malloc(&instance, size);
		if (!offset)
			throw std::bad_alloc();
		memcpy(instance.w2c_memory.checked(offset, size), PyBytes_AS_STRING(bytes.ptr()), size);
		return offset;
	}
public:
	Host(py::bytes rom, py::bytes start) {
		if (!GameBoy::supportedCartridge(reinterpret_cast<const u8*>(PyBytes_AS_STRING(rom.ptr())), py::len(rom)))
			throw py::value_error("Unsupported DMG cartridge type, ROM size or RAM configuration");
		initializeData(instance.w2c_memory);
		w2c_gb_0x5Finitialize(&instance);
		const u32 offset = copyBuffer(rom);
		if (w2c_gb_loadCartridge(&instance, offset, py::len(rom)) != 0)
			throw py::value_error("Unsupported DMG cartridge");
		w2c_gb_free(&instance, offset);
		if (py::len(start)) {
			if (py::len(start) != w2c_gb_legacySize(&instance))
				throw py::value_error("Incompatible Gambatte legacy state");
			legacy = copyBuffer(start);
		}
		batteryOffset = w2c_gb_ramBlock(&instance, 1);
		batteryLength = w2c_gb_batterySize(&instance);
	}
	void step(u32 buttons) { w2c_gb_frame(&instance, buttons); }
	void loadStart() {
		if (legacy) {
			w2c_gb_loadLegacy(&instance, legacy);
			return;
		}
		// Hardware resets retain battery-backed SRAM in libretro.
		auto* battery = instance.w2c_memory.checked(batteryOffset, batteryLength);
		const std::vector<u8> saved(battery, battery + batteryLength);
		w2c_gb_resetConsole(&instance);
		std::copy(saved.begin(), saved.end(), battery);
	}
	py::bytes read(u32 offset, u32 length) {
		return py::bytes(reinterpret_cast<const char*>(instance.w2c_memory.checked(offset, length)), length);
	}
	void setImage(py::bytes image) {
		if (py::len(image) != arenaBytes)
			throw py::value_error("Incompatible Game Boy arena");
		memcpy(instance.w2c_memory.checked(0, arenaBytes), PyBytes_AS_STRING(image.ptr()), arenaBytes);
		// Snapshots are taken at frame boundaries, with the guest stack unwound.
		static_cast<HostGlobals&>(instance) = HostGlobals{};
	}
	u32 video() { return w2c_gb_video(&instance); }
	u32 region(u32 index) { return w2c_gb_ramBlock(&instance, index); }
	u32 batterySize() const { return batteryLength; }
};
}

void bindHost(py::module_& m) {
	py::class_<Host>(m, "_Host")
		.def(py::init<py::bytes, py::bytes>())
		.def("step", &Host::step)
		.def("load_start", &Host::loadStart)
		.def("read", &Host::read)
		.def("set_image", &Host::setImage)
		.def("image", [](Host& host) { return host.read(0, arenaBytes); })
		.def_property_readonly("video", &Host::video)
		.def("ram_block", &Host::region)
		.def_property_readonly("battery_size", &Host::batterySize);
}
}
