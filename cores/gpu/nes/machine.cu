#include <cuda_runtime.h>
#include "gpu/execution_cuda.h"
#include "gpu/batch_cuda.h"
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include "build/machine_generated.h"
#include "build/machine_license.h"
#include "machine_snapshot.h"

namespace py = pybind11;
namespace fceumm_cuda {
using fceumm_machine::Machine;
constexpr std::size_t rom_capacity = 65536 + 32768 + 8192;
constexpr std::size_t frame_bytes = 240 * 256 * 3;

static void check(cudaError_t error) {
	if (error != cudaSuccess)
		throw std::runtime_error(cudaGetErrorString(error));
}

using Retro::Gpu::DeviceStorage;

__global__ void initialize(Machine* machines, unsigned char* rom, unsigned prg_size,
	unsigned mirror, const unsigned char* state, unsigned state_size,
	unsigned count, const unsigned char* mask) {
	const unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
	if (i >= count || (mask && !mask[i]))
		return;
	Machine& value = machines[i];
	memset(&value, 0, sizeof(value));
	value.configure(rom + 65536, prg_size, rom + 65536 + prg_size, mirror);
	value.load_legacy(state, state_size);
}

template<class T>
__global__ void advance(Machine* machines, const T* actions,
	unsigned count, const unsigned char* mask) {
	const unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
	if (i < count && (!mask || mask[i]))
		machines[i].advance(actions[i]);
}

__global__ void extract(const Machine* machines, unsigned char* ram, unsigned char* rgb,
	unsigned* faults, unsigned count) {
	const unsigned i = blockIdx.x;
	if (i >= count)
		return;
	const Machine& value = machines[i];
	for (unsigned j = threadIdx.x; j < 2048; j += blockDim.x)
		ram[std::size_t(i) * 2048 + j] = value.RAM[j];
	for (unsigned j = threadIdx.x; j < 240 * 256; j += blockDim.x) {
		const unsigned color = value.framebuffer[j] * 3;
		for (unsigned c = 0; c < 3; ++c)
			rgb[std::size_t(i) * frame_bytes + j * 3 + c] = value.rgb_palette[color + c];
	}
	if (threadIdx.x == 0) {
		faults[i * 2] = value.fault;
		faults[i * 2 + 1] = value.X.PC;
	}
}

__global__ void set_budget(Machine* machines, unsigned count, std::uint64_t budget) {
	const unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
	if (i < count)
		machines[i].instruction_budget = budget;
}

__global__ void clear_faults(Machine* machines, unsigned count) {
	const unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
	if (i < count)
		machines[i].fault = 0;
}

__global__ void poke(Machine* machines, unsigned count, unsigned address, unsigned char value) {
	const unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
	if (i < count)
		machines[i].RAM[address] = value;
}

class CudaBatch {
public:
	CudaBatch(unsigned count, unsigned seed, py::bytes rom_bytes, py::bytes initial_state)
		: m_count(count) {
		if (count < 1 || count > 65536)
			throw py::value_error("num_envs must be 1 through 65536");
		const std::string bytes = rom_bytes;
		const std::string state = initial_state;
		if (bytes.size() < 16 || bytes.compare(0, 4, "NES\x1a") ||
			(bytes[4] != 1 && bytes[4] != 2) || bytes[5] != 1 ||
			(static_cast<unsigned char>(bytes[6]) & 0xfe) || bytes[7] || bytes[9])
			throw py::value_error("Only NTSC NROM with CHR ROM and standard joypads is supported");
		m_prg_size = static_cast<unsigned char>(bytes[4]) * 16384;
		m_mirror = bytes[6] & 1;
		if (bytes.size() != 16 + m_prg_size + 8192 || state.size() > 1024 * 1024)
			throw py::value_error("Invalid NROM or legacy state size");
		m_state_size = state.size();
		auto sha256 = py::module::import("hashlib").attr("sha256");
		m_rom_hash = sha256(rom_bytes).attr("hexdigest")().cast<std::string>();
		m_state_hash = sha256(initial_state).attr("hexdigest")().cast<std::string>();
		int device;
		check(cudaGetDevice(&device));
		m_execution_width = Retro::Gpu::executionWidth(count, device);
		m_storage = std::make_shared<DeviceStorage>();
		Retro::Gpu::ensureStackSize(32768);
		m_storage->allocateBytes(m_machines, sizeof(Machine) * count);
		m_storage->allocateBytes(m_rom, rom_capacity);
		m_storage->allocateBytes(m_state, std::max(std::size_t(1), state.size()));
		m_storage->allocateBytes(m_actions, count);
		m_storage->allocateBytes(m_mask, count);
		m_storage->allocateBytes(m_ram, std::size_t(count) * 2048);
		m_storage->allocateBytes(m_rgb, std::size_t(count) * frame_bytes);
		m_storage->allocateBytes(m_faults, std::size_t(count) * 2 * sizeof(unsigned));
		std::vector<unsigned char> mapped(rom_capacity);
		std::memcpy(mapped.data() + 65536, bytes.data() + 16, bytes.size() - 16);
		check(cudaMemcpy(m_rom, mapped.data(), mapped.size(), cudaMemcpyHostToDevice));
		if (!state.empty())
			check(cudaMemcpy(m_state, state.data(), state.size(), cudaMemcpyHostToDevice));
		check(cudaMemset(m_actions, 0, count));
		initialize_machines(nullptr);
		if (py::len(faults(false)))
			throw py::value_error("Invalid or unsupported FCEU legacy state");
	}

	void reset_envs(py::array_t<unsigned char, py::array::c_style> mask, bool advance_frame) {
		check_device();
		Retro::Gpu::validateResetMask(mask, m_count);
		check(cudaMemcpy(m_mask, mask.data(), m_count, cudaMemcpyHostToDevice));
		initialize_machines(m_mask);
		if (advance_frame) {
			check(cudaMemset(m_actions, 0, m_count));
			run(m_actions, m_mask);
		}
	}
	py::object step(py::array_t<unsigned char, py::array::c_style> actions,
		bool render_frame, bool copy_obs) {
		check_device();
		validate_vector(actions, "actions");
		check(cudaMemcpy(m_actions, actions.data(), m_count, cudaMemcpyHostToDevice));
		run(m_actions, nullptr);
		return copy_obs ? py::object(ram()) : py::none();
	}
	void set_execution_width(unsigned width) {
		check_device();
		if (!width || width > 128 || (width & (width - 1)))
			throw py::value_error("Execution width must be a power of two from 1 through 128");
		m_execution_width = width;
	}
	void step_device(py::object actions, bool auto_reset, bool synchronize) {
		check_device();
		if (auto_reset)
			throw py::value_error("Native FCEUmm auto-reset is unsupported");
		if (!py::hasattr(actions, "__cuda_array_interface__"))
			throw py::type_error("Expected a CUDA uint8 action array");
		py::dict interface = actions.attr("__cuda_array_interface__").cast<py::dict>();
		if (interface["shape"].cast<std::vector<py::ssize_t>>() != std::vector<py::ssize_t>{ m_count } ||
			interface["typestr"].cast<std::string>() != "|u1")
			throw py::value_error("Expected CUDA uint8 actions shaped (num_envs,)");
		if (interface.contains("strides") && !interface["strides"].is_none() &&
			interface["strides"].cast<std::vector<py::ssize_t>>() != std::vector<py::ssize_t>{ 1 })
			throw py::value_error("CUDA actions must be contiguous");
		const auto address = interface["data"].cast<py::tuple>()[0].cast<std::uintptr_t>();
		if (!address)
			throw py::value_error("CUDA action pointer is null");
		const auto* pointer = reinterpret_cast<const unsigned char*>(address);
		cudaPointerAttributes attributes{};
		check(cudaPointerGetAttributes(&attributes, pointer));
		if ((attributes.type != cudaMemoryTypeDevice && attributes.type != cudaMemoryTypeManaged) ||
			attributes.device != m_storage->device)
			throw py::value_error("CUDA actions belong to another device");
		Retro::Gpu::waitForProducer(interface);
		run(pointer, nullptr);
	}
	py::array_t<unsigned char> ram() {
		check_device();
		py::array_t<unsigned char> result({ py::ssize_t(m_count), py::ssize_t(2048) }, { 2048, 1 });
		check(cudaMemcpy(result.mutable_data(), m_ram, std::size_t(m_count) * 2048, cudaMemcpyDeviceToHost));
		return result;
	}
	py::array_t<unsigned char> render() {
		check_device();
		py::array_t<unsigned char> result(
			{ py::ssize_t(m_count), py::ssize_t(240), py::ssize_t(256), py::ssize_t(3) },
			{ py::ssize_t(frame_bytes), py::ssize_t(256 * 3), py::ssize_t(3), py::ssize_t(1) });
		check(cudaMemcpy(result.mutable_data(), m_rgb, std::size_t(m_count) * frame_bytes, cudaMemcpyDeviceToHost));
		return result;
	}
	// Capture the Python receiver itself. A CudaBatch pointer alone can refer to
	// the base subobject of the public Batch and lose its owning Python wrapper.
	static py::object ram_device(py::object owner) {
		auto& batch = owner.cast<CudaBatch&>();
		batch.check_device();
		return Retro::Gpu::deviceView(std::move(owner), batch.m_ram, py::make_tuple(batch.m_count, 2048));
	}
	static py::object frames_device(py::object owner) {
		auto& batch = owner.cast<CudaBatch&>();
		batch.check_device();
		return Retro::Gpu::deviceView(std::move(owner), batch.m_rgb, py::make_tuple(batch.m_count, 240, 256, 3));
	}
	void step_words(py::object actions) {
		check_device();
		run(Retro::Gpu::deviceActionMasks(actions, m_count, m_storage->device), nullptr);
	}
	py::array_t<unsigned> fault_codes() {
		check_device();
		py::array_t<unsigned> result(m_count);
		check(cudaMemcpy2D(result.mutable_data(), sizeof(unsigned), m_faults, 2 * sizeof(unsigned),
			sizeof(unsigned), m_count, cudaMemcpyDeviceToHost));
		return result;
	}
	void render_device() { check_device(); }
	py::dict faults(bool clear) {
		check_device();
		std::vector<unsigned> values(std::size_t(m_count) * 2);
		check(cudaMemcpy(values.data(), m_faults, values.size() * sizeof(unsigned), cudaMemcpyDeviceToHost));
		py::dict result;
		for (unsigned i = 0; i < m_count; ++i)
			if (values[i * 2])
				result[py::int_(i)] = py::make_tuple(values[i * 2 + 1], -static_cast<int>(values[i * 2]));
		if (clear) {
			clear_faults<<<blocks(), 32>>>(m_machines, m_count);
			extract_machines();
		}
		return result;
	}
	void set_instruction_budget(std::uint64_t budget) {
		check_device();
		if (!budget)
			throw py::value_error("Instruction budget must be positive");
		set_budget<<<blocks(), 32>>>(m_machines, m_count, budget);
		check(cudaGetLastError());
		check(cudaDeviceSynchronize());
	}
	void poke_ram(unsigned address, unsigned value) {
		check_device();
		if (address >= 2048 || value > 255)
			throw py::value_error("Invalid RAM address or byte");
		poke<<<blocks(), 32>>>(m_machines, m_count, address, value);
		extract_machines();
	}
	py::dict capture_state() {
		check_device();
		DeviceStorage scratch;
		Machine* encoded;
		unsigned* errors;
		scratch.allocateBytes(encoded, std::size_t(m_count) * sizeof(Machine));
		scratch.allocateBytes(errors, std::size_t(m_count) * sizeof(unsigned));
		check(cudaMemcpy(encoded, m_machines, std::size_t(m_count) * sizeof(Machine), cudaMemcpyDeviceToDevice));
		code_snapshot<<<blocks(), 32>>>(encoded, m_machines, m_rom, errors, m_count, true);
		check_snapshot_errors(errors);
		auto host = std::unique_ptr<Machine[]>(new Machine[m_count]);
		check(cudaMemcpy(host.get(), encoded, std::size_t(m_count) * sizeof(Machine), cudaMemcpyDeviceToHost));
		py::dict fields;
		for (const auto& field : fceumm_machine::snapshot_fields) {
			std::string value(std::size_t(m_count) * field.size, '\0');
			for (unsigned i = 0; i < m_count; ++i)
				std::memcpy(&value[i * field.size], reinterpret_cast<const char*>(host.get() + i) + field.offset, field.size);
			fields[field.name] = py::bytes(value);
		}
		py::dict result;
		result["schema"] = fceumm_snapshot_schema;
		result["core"] = "FCEUmm";
		result["num_envs"] = m_count;
		result["rom_sha256"] = m_rom_hash;
		result["initial_state_sha256"] = m_state_hash;
		result["fields"] = fields;
		return result;
	}
	void validate_state(py::dict state) { load_state(state, false); }
	void restore_state(py::dict state) { load_state(state, true); }
	std::size_t state_bytes() const { return sizeof(Machine); }

private:
	unsigned blocks() const { return (m_count + 31) / 32; }
	void check_device() const {
		int current;
		check(cudaGetDevice(&current));
		if (current != m_storage->device)
			throw std::runtime_error("CUDA device changed during batch lifetime");
	}
	void validate_vector(const py::array_t<unsigned char, py::array::c_style>& values, const char* label) const {
		if (values.ndim() != 1 || values.shape(0) != m_count)
			throw py::value_error(std::string(label) + " must have shape (num_envs,)");
	}
	void initialize_machines(const unsigned char* mask) {
		initialize<<<blocks(), 32>>>(m_machines, m_rom, m_prg_size, m_mirror, m_state, m_state_size, m_count, mask);
		extract_machines();
	}
	template<class T>
	void run(const T* actions, const unsigned char* mask) {
		advance<<<(m_count + m_execution_width - 1) / m_execution_width, m_execution_width>>>(
		    m_machines, actions, m_count, mask);
		extract_machines();
	}
	void extract_machines() {
		check(cudaGetLastError());
		extract<<<m_count, 256>>>(m_machines, m_ram, m_rgb, m_faults, m_count);
		check(cudaGetLastError());
		check(cudaStreamSynchronize(nullptr));
	}
	void check_snapshot_errors(unsigned* errors) const {
		check(cudaGetLastError());
		std::vector<unsigned> values(m_count);
		check(cudaMemcpy(values.data(), errors, std::size_t(m_count) * sizeof(unsigned), cudaMemcpyDeviceToHost));
		if (std::any_of(values.begin(), values.end(), [](unsigned value) { return value != 0; }))
			throw py::value_error("Invalid FCEUmm snapshot pointers or callbacks");
	}
	void load_state(py::dict state, bool commit) {
		check_device();
		for (const char* name : { "schema", "core", "num_envs", "rom_sha256", "initial_state_sha256", "fields" })
			if (!state.contains(name))
				throw py::value_error("Invalid FCEUmm snapshot");
		if (py::len(state) != 6 || state["schema"].cast<std::string>() != fceumm_snapshot_schema ||
			state["core"].cast<std::string>() != "FCEUmm" ||
			state["num_envs"].cast<unsigned>() != m_count ||
			state["rom_sha256"].cast<std::string>() != m_rom_hash ||
			state["initial_state_sha256"].cast<std::string>() != m_state_hash)
			throw py::value_error("FCEUmm snapshot schema, ROM, or initial state mismatch");
		py::dict fields = state["fields"].cast<py::dict>();
		if (py::len(fields) != sizeof(fceumm_machine::snapshot_fields) / sizeof(fceumm_machine::snapshot_fields[0]))
			throw py::value_error("Invalid FCEUmm snapshot field count");
		auto host = std::unique_ptr<Machine[]>(new Machine[m_count]());
		for (const auto& field : fceumm_machine::snapshot_fields) {
			if (!fields.contains(field.name) || !PyBytes_Check(fields[field.name].ptr()))
				throw py::value_error("Invalid FCEUmm snapshot field");
			const std::string value = fields[field.name].cast<std::string>();
			if (value.size() != std::size_t(m_count) * field.size)
				throw py::value_error("Invalid FCEUmm snapshot field length");
			for (unsigned i = 0; i < m_count; ++i)
				std::memcpy(reinterpret_cast<char*>(host.get() + i) + field.offset, value.data() + i * field.size, field.size);
		}
		DeviceStorage scratch;
		Machine* decoded;
		unsigned* errors;
		scratch.allocateBytes(decoded, std::size_t(m_count) * sizeof(Machine));
		scratch.allocateBytes(errors, std::size_t(m_count) * sizeof(unsigned));
		check(cudaMemcpy(decoded, host.get(), std::size_t(m_count) * sizeof(Machine), cudaMemcpyHostToDevice));
		code_snapshot<<<blocks(), 32>>>(decoded, m_machines, m_rom, errors, m_count, false);
		check_snapshot_errors(errors);
		if (commit) {
			check(cudaMemcpy(m_machines, decoded, std::size_t(m_count) * sizeof(Machine), cudaMemcpyDeviceToDevice));
			extract_machines();
		}
	}
	unsigned m_count, m_prg_size, m_mirror, m_state_size;
	unsigned m_execution_width = 32;
	std::string m_rom_hash, m_state_hash;
	std::shared_ptr<DeviceStorage> m_storage;
	Machine* m_machines = nullptr;
	unsigned char *m_rom = nullptr, *m_state = nullptr, *m_actions = nullptr;
	unsigned char *m_mask = nullptr, *m_ram = nullptr, *m_rgb = nullptr;
	unsigned* m_faults = nullptr;
};

// Keep the original diagnostic interface available to native users.
struct Batch : CudaBatch {
	Batch(unsigned count, py::bytes rom, py::bytes state) : CudaBatch(count, 1, rom, state) {}
};

}

PYBIND11_MODULE(_nes_cuda, module) {
	using namespace fceumm_cuda;
	Retro::Gpu::bindGpuAbi(module);
	module.attr("snapshot_schema") = fceumm_snapshot_schema;
	module.attr("core") = "FCEUmm";
	module.attr("source_tree") = "3aaa3a62b80bbb3c3d5056aaac252c92724295bc";
	module.attr("machine_license") = fceumm_license;
	module.def("current_device", []() { int value; check(cudaGetDevice(&value)); return value; });
	module.def("device_count", []() { int value; check(cudaGetDeviceCount(&value)); return value; });
	module.attr("game_backend_ready") = true;
	module.attr("DeviceArray") = py::module_::import("stable_retro.gpu.reference").attr("DeviceArray");
	py::class_<CudaBatch>(module, "CudaBatch")
		.def(py::init<unsigned, unsigned, py::bytes, py::bytes>(),
			py::arg("num_envs"), py::arg("seed"), py::arg("rom"), py::arg("state") = py::bytes())
		.def("set_execution_width", &CudaBatch::set_execution_width)
		.def_property_readonly("name", [](const CudaBatch&) { return "cuda-console"; })
		.def_property_readonly("state_bytes", &CudaBatch::state_bytes)
		.def("reset_envs", &CudaBatch::reset_envs, py::arg("mask").noconvert(), py::arg("advance") = true)
		.def("step", &CudaBatch::step, py::arg("actions").noconvert(),
			py::arg("render_frame") = false, py::arg("copy_obs") = false)
		.def("step_device", &CudaBatch::step_device, py::arg("actions"),
			py::arg("auto_reset") = false, py::arg("synchronize") = true)
		.def("ram", &CudaBatch::ram)
		.def("ram_device", &CudaBatch::ram_device)
		.def("render", &CudaBatch::render)
		.def("render_device", &CudaBatch::render_device)
		.def("frames_device", &CudaBatch::frames_device)
		.def("capture_state", &CudaBatch::capture_state)
		.def("validate_state", &CudaBatch::validate_state)
		.def("restore_state", &CudaBatch::restore_state)
		.def("faults", &CudaBatch::faults, py::arg("clear") = false)
		.def("set_instruction_budget", &CudaBatch::set_instruction_budget)
		.def("poke_ram", &CudaBatch::poke_ram);
	py::class_<Batch, CudaBatch>(module, "Batch")
		.def(py::init<unsigned, py::bytes, py::bytes>())
		.def("faults", &Batch::fault_codes)
		.def("step_device", &Batch::step_words)
		.def("step_device", &Batch::step_device, py::arg("actions"), py::arg("auto_reset"), py::arg("synchronize"));
}
