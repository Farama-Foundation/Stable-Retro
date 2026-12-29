// SPDX-License-Identifier: GPL-2.0-only
#include <cuda_runtime.h>
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>
#include "gpu/execution_cuda.h"
#include "gpu/batch_cuda.h"
#include "device.h"
#include <algorithm>
#include <array>
#include <memory>
#include <vector>
#include <utility>

namespace py = pybind11;
namespace GambatteCuda {
#include "module.inc"

void bindHost(py::module_& module);

using Retro::Gpu::check;
using Retro::Gpu::currentDevice;
using Retro::Gpu::DeviceStorage;

using Bytes = py::array_t<uint8_t, py::array::c_style>;
using Actions = py::array_t<uint16_t, py::array::c_style>;

constexpr unsigned ramBytes = 24864, pixelCount = 144 * 160;
constexpr char snapshotSchema[] = "gambatte-arenas-v2";
struct Layout {
	unsigned video;
	unsigned ram[6];
};

__global__ void extract(const uint8_t* arenas, Layout layout, uint8_t* ram, uint8_t* rgb) {
	unsigned lane = blockIdx.y, i = blockIdx.x * blockDim.x + threadIdx.x;
	auto base = arenas + size_t(lane) * arenaBytes;
	if (i < ramBytes) {
		unsigned offset = 0;
		if (i < 8192)
			offset = layout.ram[0] + i;
		else if (i < 16384)
			offset = layout.ram[1] ? layout.ram[1] + i - 8192 : 0;
		else if (i < 20480)
			offset = layout.ram[2] + i - 16384;
		else if (i < 24576)
			offset = layout.ram[3] + i - 20480;
		else if (i < 24736)
			offset = layout.ram[4] + i - 24576;
		else
			offset = layout.ram[5] + i - 24736;
		ram[size_t(lane) * ramBytes + i] = offset ? base[offset] : 0;
	}
	if (i < pixelCount) {
		uint16_t color = reinterpret_cast<const uint16_t*>(base + layout.video)[i];
		auto out = rgb + (size_t(lane) * pixelCount + i) * 3;
		out[0] = (color & 0xf800) >> 8;
		out[1] = (color & 0x07e0) >> 3;
		out[2] = (color & 0x001f) << 3;
	}
}

std::string hash(py::bytes buffer, const char* algorithm = "sha256") {
	return py::module_::import("hashlib").attr(algorithm)(buffer).attr("hexdigest")().cast<std::string>();
}

class Batch {
	DeviceStorage storage;
	unsigned n, width;
	Layout layout{};
	uint8_t *arenas, *mask, *ram, *rgb, *fault;
	uint16_t* actions;
	py::object host;
	py::bytes initial;
	std::string romHash, startHash;
	bool atInitialImage = true;
	bool mixAudio = true;
	void checkDevice() const {
		if (currentDevice() != storage.device)
			throw py::value_error("CUDA device mismatch");
	}
	uint8_t* lane(unsigned index) { return arenas + size_t(index) * arenaBytes; }
	py::bytes laneImage(unsigned index) {
		py::bytes image(nullptr, arenaBytes);
		check(cudaMemcpy(PyBytes_AsString(image.ptr()), lane(index), arenaBytes, cudaMemcpyDeviceToHost));
		return image;
	}
	void upload(unsigned index, py::bytes image) {
		if (py::len(image) != arenaBytes)
			throw py::value_error("Incompatible Game Boy arena");
		check(cudaMemcpy(lane(index), PyBytes_AsString(image.ptr()), arenaBytes, cudaMemcpyHostToDevice));
	}
	void initializeLanes(py::bytes image) {
		upload(0, image);
		for (unsigned initialized = 1; initialized < n; initialized *= 2) {
			const unsigned copies = std::min(initialized, n - initialized);
			check(cudaMemcpy(lane(initialized), arenas, size_t(copies) * arenaBytes, cudaMemcpyDeviceToDevice));
		}
	}
	void extractOutputs() {
		extract<<<dim3((ramBytes + 255) / 256, n), 256>>>(arenas, layout, ram, rgb);
		check(cudaGetLastError());
	}
	void run(const uint16_t* input, const uint8_t* selected) {
		atInitialImage = false;
		launchFrame(width, n, arenas, initialStack, input, selected, fault, mixAudio);
		check(cudaGetLastError());
		extractOutputs();
	}
	py::object view(uint8_t* p, py::tuple shape) {
		checkDevice();
		return Retro::Gpu::deviceView(py::cast(this, py::return_value_policy::reference), p, shape);
	}
	Bytes download(uint8_t* p, std::vector<py::ssize_t> shape) {
		checkDevice();
		Bytes result(shape);
		check(cudaMemcpy(result.mutable_data(), p, result.size(), cudaMemcpyDeviceToHost));
		return result;
	}

public:
	Batch(unsigned count, py::bytes rom, py::bytes start)
		: n(count)
		, romHash(hash(rom, "sha1"))
		, startHash(hash(start)) {
		const bool gameplay = py::len(start) > 0;
		if (!n || n > 4096)
			throw py::value_error("Expected 1 to 4096 Game Boy environments");
		host = py::module_::import("stable_retro.gpu.gameboy").attr("GambatteHost")(
			py::none(), rom, gameplay ? py::object(start) : py::object(py::none()));
		// PyRetroEmulator takes one frame, and RetroEnv takes a second before its first reset.
		host.attr("step")(0);
		if (gameplay)
			host.attr("step")(0);
		initial = host.attr("image")().cast<py::bytes>();
		layout.video = host.attr("video").cast<unsigned>();
		auto regions = host.attr("regions").cast<std::array<unsigned, 6>>();
		std::copy(regions.begin(), regions.end(), layout.ram);
		unsigned sizes[] = { 8192, 8192, 4096, 4096, 160, 128 };
		for (unsigned i = 0; i < 6; ++i)
			if (layout.ram[i] > arenaBytes - sizes[i] || (!layout.ram[i] && i != 1))
				throw py::value_error("Invalid Game Boy memory layout");
		if (layout.video % 2 || layout.video > arenaBytes - pixelCount * 2)
			throw py::value_error("Invalid Game Boy framebuffer");
		Retro::Gpu::ensureStackSize(32768);
		width = Retro::Gpu::executionWidth(n, storage.device);
		arenas = storage.allocate<uint8_t>(size_t(n) * arenaBytes);
		actions = storage.allocate<uint16_t>(n);
		mask = storage.allocate<uint8_t>(n);
		fault = storage.allocate<uint8_t>(n);
		ram = storage.allocate<uint8_t>(size_t(n) * ramBytes);
		rgb = storage.allocate<uint8_t>(size_t(n) * pixelCount * 3);
		check(cudaMemset(fault, 0, n));
		initializeLanes(initial);
		extractOutputs();
	}
	bool getMixAudio() const { return mixAudio; }
	void setMixAudio(bool enabled) { mixAudio = enabled; }
	void setExecutionWidth(unsigned value) {
		if (!value || value > 128 || (value & (value - 1)))
			throw py::value_error("Execution width must be a power of two in 1..128");
		width = value;
	}
	void reset(Bytes selected, bool advance) {
		checkDevice();
		Retro::Gpu::validateResetMask(selected, n);
		if (!advance)
			throw py::value_error("Reset requires advancing the initial frame");
		if (std::none_of(selected.data(), selected.data() + n, [](uint8_t x) { return x != 0; }))
			return;
		const bool resetAll = std::all_of(selected.data(), selected.data() + n, [](uint8_t x) { return x != 0; });
		if (atInitialImage && resetAll) {
			initializeLanes(host.attr("reset_image")(initial).cast<py::bytes>());
		} else {
			// Prepare every selected state before committing any of the resets.
			std::vector<std::pair<unsigned, py::bytes>> updates;
			for (unsigned i = 0; i < n; ++i) {
				if (!selected.data()[i])
					continue;
				updates.emplace_back(i, host.attr("reset_image")(laneImage(i)).cast<py::bytes>());
			}
			for (const auto& update : updates)
				upload(update.first, update.second);
		}
		check(cudaMemcpy(mask, selected.data(), n, cudaMemcpyHostToDevice));
		run(nullptr, mask);
	}
	void step(Actions input, py::object active = py::none()) {
		checkDevice();
		if (input.ndim() != 1 || input.size() != n ||
			std::any_of(input.data(), input.data() + n, [](uint16_t x) { return x > 511; }))
			throw py::value_error("Invalid Game Boy action masks");
		if (!active.is_none()) {
			const auto selected = active.cast<Bytes>();
			if (selected.ndim() != 1 || selected.size() != n ||
				std::any_of(selected.data(), selected.data() + n, [](uint8_t x) { return x > 1; }))
				throw py::value_error("Invalid Game Boy active mask");
			std::vector<uint16_t> masked(input.data(), input.data() + n);
			for (unsigned i = 0; i < n; ++i)
				if (!selected.data()[i])
					masked[i] = skipFrame;
			check(cudaMemcpy(actions, masked.data(), n * sizeof(uint16_t), cudaMemcpyHostToDevice));
		} else {
			check(cudaMemcpy(actions, input.data(), n * sizeof(uint16_t), cudaMemcpyHostToDevice));
		}
		run(actions, nullptr);
	}
	void stepDevice(py::object input) {
		checkDevice();
		const auto* p = Retro::Gpu::deviceActionMasks(input, n, storage.device);
		std::vector<uint16_t> downloaded(n);
		check(cudaMemcpy(actions, p, n * sizeof(uint16_t), cudaMemcpyDeviceToDevice));
		check(cudaMemcpy(downloaded.data(), actions, n * sizeof(uint16_t), cudaMemcpyDeviceToHost));
		if (std::any_of(downloaded.begin(), downloaded.end(), [](uint16_t x) { return x > 511; }))
			throw py::value_error("Invalid Game Boy action masks");
		run(actions, nullptr);
	}

	Bytes getRam() { return download(ram, { n, ramBytes }); }
	Bytes render() { return download(rgb, { n, 144, 160, 3 }); }
	Bytes faults() { return download(fault, { n }); }
	py::object deviceRam() { return view(ram, py::make_tuple(n, ramBytes)); }
	py::object deviceRgb() { return view(rgb, py::make_tuple(n, 144, 160, 3)); }
	py::dict capture() {
		checkDevice();
		auto codes = faults();
		if (std::any_of(codes.data(), codes.data() + n, [](uint8_t code) { return code != 0; }))
			throw py::value_error("Cannot checkpoint a faulted Game Boy console");
		auto codec = py::module_::import("stable_retro.gpu.gameboy");
		auto pack = codec.attr("pack_arena");
		py::tuple lanes(n);
		for (unsigned i = 0; i < n; ++i)
			lanes[i] = pack(initial, laneImage(i));
		py::dict result;
		result["schema"] = snapshotSchema;
		result["initial_sha256"] = hash(initial);
		result["module_sha256"] = moduleSha;
		result["rom"] = romHash;
		result["start"] = startHash;
		result["count"] = n;
		result["arenas"] = lanes;
		result["sha256"] = codec.attr("arena_digest")(lanes, n, arenaBytes);
		return result;
	}
	void validate(py::dict state) {
		checkDevice();
		if (!state.contains("schema") || !state.contains("sha256") ||
			!state.contains("module_sha256") || state["module_sha256"].cast<std::string>() != moduleSha ||
			!state.contains("rom") || state["rom"].cast<std::string>() != romHash ||
			!state.contains("start") || state["start"].cast<std::string>() != startHash ||
			!state.contains("count") || state["count"].cast<unsigned>() != n)
			throw py::value_error("Invalid Gambatte checkpoint");
		const auto schema = state["schema"].cast<std::string>();
		if (schema == snapshotSchema) {
			auto codec = py::module_::import("stable_retro.gpu.gameboy");
			if (!state.contains("initial_sha256") || state["initial_sha256"].cast<std::string>() != hash(initial))
				throw py::value_error("Incompatible Game Boy checkpoint base image");
			if (!state.contains("arenas") || state["sha256"].cast<std::string>() !=
				codec.attr("arena_digest")(state["arenas"], n, arenaBytes).cast<std::string>())
				throw py::value_error("Invalid Game Boy checkpoint digest");
			return;
		}
		if (schema != "gambatte-inputs-v1" ||
			!state.contains("inputs") || !py::isinstance<py::bytes>(state["inputs"]) ||
			py::len(state["inputs"]) % (2 * n) ||
			state["sha256"].cast<std::string>() != hash(state["inputs"].cast<py::bytes>()))
			throw py::value_error("Invalid Gambatte checkpoint");
		auto bytes = state["inputs"].cast<py::bytes>();
		auto raw = reinterpret_cast<const unsigned char*>(PyBytes_AsString(bytes.ptr()));
		for (size_t offset = 0; offset < py::len(bytes); offset += 2) {
			unsigned value = raw[offset] + 256u * raw[offset + 1];
			if (value > skipFrame)
				throw py::value_error("Invalid Game Boy checkpoint action");
		}
	}
	void restore(py::dict state) {
		validate(state);
		auto codec = py::module_::import("stable_retro.gpu.gameboy");
		auto frames = state["schema"].cast<std::string>() == snapshotSchema
			? codec.attr("restore_arenas")(initial, state["arenas"])
			: codec.attr("restore_history")(host, initial, state["inputs"], n);
		// Stage every lane before committing the batch, including legacy input replays.
		uint8_t* candidate;
		const size_t totalBytes = size_t(n) * arenaBytes;
		check(cudaMalloc(&candidate, totalBytes));
		std::unique_ptr<uint8_t, decltype(&cudaFree)> scratch(candidate, cudaFree);
		unsigned i = 0;
		for (auto item : frames) {
			auto image = item.cast<py::bytes>();
			if (i >= n || py::len(image) != arenaBytes)
				throw py::value_error("Invalid replay image");
			check(cudaMemcpy(candidate + size_t(i++) * arenaBytes, PyBytes_AsString(image.ptr()), arenaBytes, cudaMemcpyHostToDevice));
		}
		if (i != n)
			throw py::value_error("Incomplete Game Boy checkpoint");
		check(cudaMemcpy(arenas, candidate, totalBytes, cudaMemcpyDeviceToDevice));
		atInitialImage = false;
		check(cudaMemset(fault, 0, n));
		extractOutputs();
	}
};
PYBIND11_MODULE(_gb_cuda, m) {
	Retro::Gpu::bindGpuAbi(m, Retro::Gpu::AudioMixToggle | Retro::Gpu::NativeGambatteHost);
	bindHost(m);
	m.attr("snapshot_schema") = snapshotSchema;
	m.attr("game_backend_ready") = true;
	m.attr("core") = "Gambatte";
	m.attr("machine_license") = machineLicense;
	m.def("host_module", []() { return py::bytes(reinterpret_cast<const char*>(moduleBytes), sizeof(moduleBytes)); });
	m.def("device_count", []() {
		int n = 0;
		check(cudaGetDeviceCount(&n));
		return n;
	});
	m.def("current_device", &currentDevice);
	py::class_<Batch>(m, "Batch")
		.def(py::init<unsigned, py::bytes, py::bytes>())
		.def("reset_envs", &Batch::reset, py::arg("mask").noconvert(), py::arg("advance") = true)
		.def("step", &Batch::step, py::arg("input"), py::arg("active") = py::none())
		.def("step_device", &Batch::stepDevice)
		.def("set_execution_width", &Batch::setExecutionWidth)
		.def_property("mix_audio", &Batch::getMixAudio, &Batch::setMixAudio)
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
