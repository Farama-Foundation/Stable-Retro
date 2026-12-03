#include <cuda_runtime.h>
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>
#include "gpu/execution_cuda.h"
#include "legacy_state.h"
#include "cartridge.h"
#include <cstring>
#include <memory>
#include <vector>

namespace py = pybind11;
namespace Atari2600 {

void check(cudaError_t e) {
	if (e != cudaSuccess)
		throw std::runtime_error(cudaGetErrorString(e));
}

using Bytes = py::array_t<uint8_t, py::array::c_style>;
using Actions = py::array_t<uint16_t, py::array::c_style>;

__global__ void advance(State* states, const State* initial, const Tables* tables, const uint8_t* rom,
	unsigned romMask, Controller controller, unsigned count, const uint16_t* actions, const uint8_t* reset, uint8_t* fault) {
	const unsigned i = blockDim.x * blockIdx.x + threadIdx.x;
	if (i >= count || (reset && !reset[i]))
		return;
	State& s = states[i];
	if (reset)
		s = *initial;
	Machine{ s, *tables, rom, romMask, controller }.frame(reset ? 0 : actions[i]);
	fault[i] = s.fault;
}

__global__ void extract(const State* states, const Tables* tables, uint8_t* ram, uint8_t* rgb) {
	const unsigned env = blockIdx.y, pixel = blockIdx.x * blockDim.x + threadIdx.x;
	if (pixel >= 210 * 160)
		return;
	const State& s = states[env];
	if (pixel < 128)
		ram[env * 128 + pixel] = s.myRAM[pixel];
	const unsigned c = tables->palette[s.pixels[s.front][34 * 160 + pixel]];
	uint8_t* out = rgb + (env * 210 * 160 + pixel) * 3;
	out[0] = c >> 16;
	out[1] = c >> 8;
	out[2] = c;
}

int currentDevice() {
	int d;
	check(cudaGetDevice(&d));
	return d;
}

struct Storage {
	int device = currentDevice();
	std::vector<void*> allocations;
	Storage() { allocations.reserve(10); }
	~Storage() {
		int previous = device;
		cudaGetDevice(&previous);
		cudaSetDevice(device);
		for (void* p : allocations)
			cudaFree(p);
		cudaSetDevice(previous);
	}
	template<class T>
	T* allocate(size_t count) {
		T* p;
		check(cudaMalloc(&p, count * sizeof(T)));
		allocations.push_back(p);
		return p;
	}
};

std::string hash(py::bytes buffer, const char* algorithm = "sha256") {
	return py::module_::import("hashlib").attr(algorithm)(buffer).attr("hexdigest")().cast<std::string>();
}

class Batch {
	Storage storage;
	unsigned n, width;
	const Cartridge& cartridge;
	State *states, *initial;
	Tables* tables;
	uint8_t *rom, *mask, *ram, *rgb, *fault;
	uint16_t* actions;
	void checkDevice() const {
		if (currentDevice() != storage.device)
			throw py::value_error("CUDA device mismatch");
	}
	void extractOutputs() {
		extract<<<dim3((210 * 160 + 255) / 256, n), 256>>>(states, tables, ram, rgb);
		check(cudaGetLastError());
	}
	void run(const uint16_t* input, const uint8_t* selected) {
		advance<<<(n + width - 1) / width, width>>>(states, initial, tables, rom, cartridge.size - 1, cartridge.controller, n, input, selected, fault);
		check(cudaGetLastError());
		extractOutputs();
	}
	py::object view(uint8_t* p, py::tuple shape) {
		checkDevice();
		return py::module_::import("stable_retro.gpu.batch")
			.attr("DeviceArray")(py::cast(this, py::return_value_policy::reference),
				reinterpret_cast<uintptr_t>(p), shape, "|u1");
	}
	Bytes download(uint8_t* p, std::vector<py::ssize_t> shape) {
		checkDevice();
		Bytes result(shape);
		check(cudaMemcpy(result.mutable_data(), p, result.size(), cudaMemcpyDeviceToHost));
		return result;
	}

public:
	Batch(unsigned count, py::bytes romBytes, py::bytes start)
		: n(count)
		, cartridge(qualifiedCartridge(py::len(romBytes), hash(romBytes, "sha1"), hash(start))) {
		if (!n || n > 4096)
			throw py::value_error("Expected 1 to 4096 Atari environments");
		const State imported = importState(start, cartridge.stateTag);
		auto hostTables = std::unique_ptr<Tables>(new Tables{});
		hostTables->computeAllTables();
		hostTables->buildPriority();
		rom = storage.allocate<uint8_t>(cartridge.size);
		initial = storage.allocate<State>(1);
		tables = storage.allocate<Tables>(1);
		states = storage.allocate<State>(n);
		mask = storage.allocate<uint8_t>(n);
		fault = storage.allocate<uint8_t>(n);
		actions = storage.allocate<uint16_t>(n);
		ram = storage.allocate<uint8_t>(n * 128);
		rgb = storage.allocate<uint8_t>(size_t(n) * 210 * 160 * 3);
		width = Retro::Gpu::executionWidth(n, storage.device);
		check(cudaMemcpy(rom, PyBytes_AsString(romBytes.ptr()), cartridge.size, cudaMemcpyHostToDevice));
		check(cudaMemcpy(initial, &imported, sizeof(State), cudaMemcpyHostToDevice));
		check(cudaMemcpy(tables, hostTables.get(), sizeof(Tables), cudaMemcpyHostToDevice));
		check(cudaMemset(states, 0, n * sizeof(State)));
		check(cudaMemset(mask, 1, n));
		run(nullptr, mask);
	}
	void setExecutionWidth(unsigned value) {
		if (!value || value > 128 || (value & (value - 1)))
			throw py::value_error("Execution width must be a power of two in 1..128");
		width = value;
	}
	void reset(Bytes selected, bool advanceFrame) {
		checkDevice();
		if (!advanceFrame || selected.ndim() != 1 || selected.size() != n)
			throw py::value_error("Invalid Atari reset");
		check(cudaMemcpy(mask, selected.data(), n, cudaMemcpyHostToDevice));
		run(nullptr, mask);
	}
	void step(Actions input) {
		checkDevice();
		if (input.ndim() != 1 || input.size() != n)
			throw py::value_error("Invalid action mask shape");
		check(cudaMemcpy(actions, input.data(), 2 * n, cudaMemcpyHostToDevice));
		run(actions, nullptr);
	}
	void stepDevice(py::object input) {
		checkDevice();
		const py::dict a = input.attr("__cuda_array_interface__").cast<py::dict>();
		if (a["shape"].cast<std::vector<unsigned>>() != std::vector<unsigned>{ n } ||
			a["typestr"].cast<std::string>() != "<u2" ||
			(a.contains("strides") && !a["strides"].is_none() &&
				a["strides"].cast<std::vector<int>>() != std::vector<int>{ 2 }))
			throw py::value_error("Expected contiguous uint16 masks");
		auto addr = a["data"].cast<py::tuple>()[0].cast<uintptr_t>();
		if (!addr || addr % 2)
			throw py::value_error("Invalid CUDA action pointer");
		const auto* p = reinterpret_cast<const uint16_t*>(addr);
		cudaPointerAttributes info{};
		check(cudaPointerGetAttributes(&info, p));
		if ((info.type != cudaMemoryTypeDevice && info.type != cudaMemoryTypeManaged) ||
			info.device != storage.device)
			throw py::value_error("CUDA actions must belong to the batch device");
		if (!a.contains("stream") || a["stream"].is_none())
			check(cudaDeviceSynchronize());
		else {
			const auto stream = a["stream"].cast<uintptr_t>();
			if (!stream)
				throw py::value_error("Invalid CUDA producer stream");
			if (stream != 1)
				check(cudaStreamSynchronize(reinterpret_cast<cudaStream_t>(stream)));
		}
		run(p, nullptr);
	}
	Bytes getRam() { return download(ram, { n, 128 }); }
	Bytes render() { return download(rgb, { n, 210, 160, 3 }); }
	Bytes faults() { return download(fault, { n }); }
	py::object deviceRam() { return view(ram, py::make_tuple(n, 128)); }
	py::object deviceRgb() { return view(rgb, py::make_tuple(n, 210, 160, 3)); }
	py::dict capture() {
		checkDevice();
		std::string data(n * sizeof(State), '\0');
		check(cudaMemcpy(&data[0], states, data.size(), cudaMemcpyDeviceToHost));
		py::dict result;
		result["schema"] = snapshotSchema;
		result["rom_sha1"] = cartridge.romSha1;
		result["data"] = py::bytes(data);
		result["sha256"] = hash(result["data"].cast<py::bytes>());
		return result;
	}
	void validate(py::dict state) {
		checkDevice();
		const auto schema = state.contains("schema") ? state["schema"].cast<std::string>() : "";
		const bool sameCartridge = schema == snapshotSchema && state.contains("rom_sha1") &&
								   state["rom_sha1"].cast<std::string>() == cartridge.romSha1;
		// The original Pong-only build serialized the same State without a ROM field.
		// Scope this migration to the two verified machine revisions.
		constexpr char pongSchema[] = "65e5c0ef3740c6373126400782ed1a7198247a1dbb27564beda568b57e0d97ea";
		constexpr char compatibleSchema[] = "4bc4adf1ced34db6b21b7c1c03647b40048e303f36d0f8f6d76f695b169650f2";
		const bool legacyPong = !state.contains("rom_sha1") && cartridge.controller == Controller::Paddles &&
								schema == pongSchema && std::strcmp(snapshotSchema, compatibleSchema) == 0;
		if ((!sameCartridge && !legacyPong) ||
			!state.contains("data") || !py::isinstance<py::bytes>(state["data"]) ||
			py::len(state["data"]) != n * sizeof(State) || !state.contains("sha256") ||
			state["sha256"].cast<std::string>() != hash(state["data"].cast<py::bytes>()))
			throw py::value_error("Invalid Atari checkpoint");
		const char* data = PyBytes_AsString(state["data"].ptr());
		for (unsigned i = 0; i < n; ++i) {
			State candidate;
			std::memcpy(&candidate, data + i * sizeof(State), sizeof(State));
			if (!validCheckpoint(candidate))
				throw py::value_error("Invalid Atari machine state");
		}
	}
	void restore(py::dict state) {
		validate(state);
		check(cudaMemcpy(
			states, PyBytes_AsString(state["data"].ptr()), n * sizeof(State), cudaMemcpyHostToDevice));
		check(cudaMemset(fault, 0, n));
		extractOutputs();
	}
};

PYBIND11_MODULE(_atari2600_cuda, m) {
	m.attr("game_backend_ready") = true;
	m.attr("core") = "Stella";
	m.attr("machine_license") = license;
	m.def("device_count", []() {
		int n = 0;
		check(cudaGetDeviceCount(&n));
		return n;
	});
	m.def("current_device", &currentDevice);
	py::class_<Batch>(m, "Batch")
		.def(py::init<unsigned, py::bytes, py::bytes>())
		.def("reset_envs", &Batch::reset, py::arg("mask"), py::arg("advance") = true)
		.def("set_execution_width", &Batch::setExecutionWidth)
		.def("step", &Batch::step)
		.def("step_device", &Batch::stepDevice)
		.def("ram", &Batch::getRam)
		.def("render", &Batch::render)
		.def("faults", &Batch::faults)
		.def("ram_device", &Batch::deviceRam)
		.def("frames_device", &Batch::deviceRgb)
		.def("capture_state", &Batch::capture)
		.def("validate_state", &Batch::validate)
		.def("restore_state", &Batch::restore);
}
}
