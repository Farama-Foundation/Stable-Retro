#include <cuda_runtime.h>
#include <pybind11/pybind11.h>
#include <pybind11/numpy.h>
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
#include "gpu/execution_cuda.h"

namespace py = pybind11;
using genesis_machine::Machine;
using genesis_machine::Bound;

struct ReferenceProfile {
	std::size_t rom_size;
	const char* rom_sha256;
	const char* state_sha256;
	unsigned peripherals;
};

#include "build/reference_profiles.h"

static void cuda_check(cudaError_t error) {
	if (error != cudaSuccess) throw std::runtime_error(cudaGetErrorString(error));
}

struct DeviceStorage {
	int device;
	std::vector<void*> allocations;
	explicit DeviceStorage(int device_) : device(device_) { allocations.reserve(10); }
	~DeviceStorage() {
		int previous = device;
		cudaGetDevice(&previous);
		cudaSetDevice(device);
		for (void* pointer : allocations) cudaFree(pointer);
		cudaSetDevice(previous);
	}
	template<typename T> void allocate(T** pointer, std::size_t size) {
		cuda_check(cudaMalloc(pointer, size));
		allocations.push_back(*pointer);
	}
};

struct DeviceArray {
	std::shared_ptr<DeviceStorage> storage;
	void* pointer;
	std::vector<py::ssize_t> shape;
	py::dict interface() const {
		py::dict result;
		py::tuple dimensions(shape.size());
		for (std::size_t i = 0; i < shape.size(); ++i) dimensions[i] = shape[i];
		result["shape"] = dimensions;
		result["strides"] = py::none();
		result["typestr"] = "|u1";
		result["data"] = py::make_tuple(reinterpret_cast<std::uintptr_t>(pointer), false);
		result["version"] = 3;
		result["stream"] = 1;
		return result;
	}
};

__device__ void configure_machine(Machine& machine, unsigned char* rom,
                                  unsigned rom_size, unsigned peripherals, unsigned char* pixels) {
	machine.initialize_defaults();
	machine.system_hw = 0x80;
	machine.romtype = 0x80;
	machine.system_clock = 53693175;
	machine.region_code = 0x80;
	machine.ext.md_cart.rom = rom;
	machine.ext.md_cart.romsize = rom_size;
	machine.config.psg_preamp = 150;
	machine.config.fm_preamp = 100;
	machine.config.hq_fm = 1;
	machine.config.hq_psg = 1;
	machine.config.dac_bits = 14;
	machine.config.addr_error = 0;
	for (unsigned i = 0; i < 8; ++i) machine.config.input[i].padtype = 3;
	machine.rominfo.peripherals = peripherals;
	machine.input.system[0] = 1;
	machine.input.system[1] = 1;
	machine.bitmap.data = pixels;
	machine.bitmap.width = 320;
	machine.bitmap.height = 313;
	machine.bitmap.pitch = 640;
}

__global__ void initialize_machines(Machine* machines, unsigned char* rom,
                                    unsigned rom_size, unsigned peripherals, unsigned char* pixels,
                                    const unsigned char* legacy, unsigned count,
                                    unsigned phase, const unsigned char* mask) {
	unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
	if (i >= count || (mask && !mask[i])) return;
	Machine& machine = machines[i];
	switch (phase) {
	case 0:
		memset(&machine, 0, sizeof(machine));
		memset(pixels + std::size_t(i) * 640 * 313, 0, 640 * 313);
		configure_machine(machine, rom, rom_size, peripherals, pixels + std::size_t(i) * 640 * 313);
		break;
	case 1: machine.gen_init(); break;
	case 2: machine.io_init(); break;
	case 3: machine.vdp_init(); break;
	case 4: machine.render_init(); break;
	case 5: machine.sound_init(); break;
	case 6: machine.state_load(const_cast<unsigned char*>(legacy)); break;
	}
}

__device__ unsigned hardware_buttons(unsigned mask) {
	const unsigned mapping[12] = {4, 6, 11, 7, 0, 1, 2, 3, 5, 9, 10, 8};
	unsigned value = 0;
	for (unsigned i = 0; i < 12; ++i) value |= ((mask >> i) & 1U) << mapping[i];
	return value;
}

__global__ void step_machines(Machine* machines, const std::uint16_t* actions,
                              unsigned count, const unsigned char* mask) {
	unsigned i = blockIdx.x * blockDim.x + threadIdx.x;
	if (i >= count || (mask && !mask[i]) || machines[i].fault) return;
	Machine& machine = machines[i];
	machine.input.pad[0] = hardware_buttons(actions[i]);
	machine.system_frame_gen(0);
	machine.sound_update(machine.mcycles_vdp);
}

__global__ void extract_machines(const Machine* machines, const std::uint16_t* pixels,
                                 unsigned char* ram, unsigned char* rgb,
                                 unsigned* faults, unsigned count) {
	unsigned env = blockIdx.x;
	if (env >= count) return;
	const Machine& machine = machines[env];
	for (unsigned j = threadIdx.x; j < 65536; j += blockDim.x)
		ram[std::size_t(env) * 65536 + j] = machine.work_ram[j ^ 1];
	for (unsigned j = threadIdx.x; j < 224 * 320; j += blockDim.x) {
		unsigned pixel = pixels[std::size_t(env) * 320 * 313 + j];
		unsigned char* dst = rgb + (std::size_t(env) * 224 * 320 + j) * 3;
		unsigned r = (pixel >> 11) & 31;
		unsigned g = (pixel >> 5) & 63;
		unsigned b = pixel & 31;
		dst[0] = r << 3;
		dst[1] = g << 2;
		dst[2] = b << 3;
	}
	if (threadIdx.x == 0) faults[env] = machine.fault;
}

class MachineBatch {
public:
	MachineBatch(unsigned count, py::bytes rom_bytes, py::bytes state_bytes)
	    : m_count(count), m_machines(nullptr), m_rom(nullptr), m_pixels(nullptr),
	      m_ram(nullptr), m_rgb(nullptr), m_actions(nullptr), m_faults(nullptr),
	      m_state(nullptr), m_mask(nullptr) {
		if (count < 1 || count > 4096) throw py::value_error("num_envs must be 1 through 4096");
		std::string rom = rom_bytes;
		std::string state = state_bytes;
		if (rom.size() > 0x400000 || state.size() != 1036288)
			throw py::value_error("Only the pinned Genesis reference ROM/state pairs are accepted");
		auto sha256 = py::module::import("hashlib").attr("sha256");
		m_rom_sha256 = sha256(rom_bytes).attr("hexdigest")().cast<std::string>();
		m_state_sha256 = sha256(state_bytes).attr("hexdigest")().cast<std::string>();
		const ReferenceProfile* profile = nullptr;
		for (const auto& reference : reference_profiles) {
			if (reference.rom_size == rom.size() && reference.rom_sha256 == m_rom_sha256 &&
			    reference.state_sha256 == m_state_sha256) {
				profile = &reference;
				break;
			}
		}
		if (!profile) throw py::value_error("Unsupported Genesis ROM/state pair");
		m_peripherals = profile->peripherals;
		m_rom_size = rom.size();
		std::vector<unsigned char> mapped_rom(10485760, 0xff);
		for (std::size_t i = 0; i < rom.size(); ++i) mapped_rom[i ^ 1] = rom[i];
		try {
			int device;
			cuda_check(cudaGetDevice(&device));
			m_execution_width = Retro::Gpu::executionWidth(count, device);
			m_storage = std::make_shared<DeviceStorage>(device);
			cuda_check(cudaDeviceSetLimit(cudaLimitStackSize, 16384));
			m_storage->allocate(&m_machines, count * sizeof(Machine));
			m_storage->allocate(&m_rom, mapped_rom.size());
			cuda_check(cudaMemcpy(m_rom, mapped_rom.data(), mapped_rom.size(), cudaMemcpyHostToDevice));
			m_storage->allocate(&m_state, state.size());
			cuda_check(cudaMemcpy(m_state, state.data(), state.size(), cudaMemcpyHostToDevice));
			m_storage->allocate(&m_pixels, std::size_t(count) * 640 * 313);
			m_storage->allocate(&m_ram, std::size_t(count) * 65536);
			m_storage->allocate(&m_rgb, std::size_t(count) * 224 * 320 * 3);
			m_storage->allocate(&m_actions, count * sizeof(std::uint16_t));
			cuda_check(cudaMemset(m_actions, 0, count * sizeof(std::uint16_t)));
			m_storage->allocate(&m_faults, count * sizeof(unsigned));
			m_storage->allocate(&m_mask, count);
			initialize(nullptr);
			extract();
		} catch (...) {
			close();
			throw;
		}
	}
	~MachineBatch() { close(); }
	void close() {
		m_storage.reset();
		m_machines = nullptr;
	}
	void set_execution_width(unsigned width) {
		check_open();
		if (!width || width > 128 || (width & (width - 1)))
			throw py::value_error("Execution width must be a power of two from 1 through 128");
		m_execution_width = width;
	}
	void reset_envs(py::array_t<unsigned char, py::array::c_style> mask, bool advance) {
		check_open();
		if (mask.ndim() != 1 || mask.size() != m_count)
			throw py::value_error("Expected one uint8 reset mask per instance");
		cuda_check(cudaMemcpy(m_mask, mask.data(), m_count, cudaMemcpyHostToDevice));
		initialize(m_mask);
		if (advance) {
			cuda_check(cudaMemset(m_actions, 0, m_count * sizeof(std::uint16_t)));
			run(m_actions, m_mask);
		}
		extract();
	}
	void step(py::array_t<std::uint16_t, py::array::c_style> actions) {
		check_open();
		if (actions.ndim() != 1 || actions.size() != m_count)
			throw py::value_error("Expected one uint16 action mask per instance");
		cuda_check(cudaMemcpy(m_actions, actions.data(), m_count * sizeof(std::uint16_t), cudaMemcpyHostToDevice));
		run(m_actions, nullptr);
		extract();
	}
	void step_device(py::object actions) {
		check_open();
		if (!py::hasattr(actions, "__cuda_array_interface__"))
			throw py::type_error("Expected a CUDA array of uint16 action masks");
		py::dict interface = actions.attr("__cuda_array_interface__").cast<py::dict>();
		auto shape = interface["shape"].cast<std::vector<py::ssize_t>>();
		auto type = interface["typestr"].cast<std::string>();
		if (shape.size() != 1 || shape[0] != m_count || type != "<u2")
			throw py::value_error("Expected a CUDA uint16 array shaped (num_envs,)");
		if (interface.contains("strides") && !interface["strides"].is_none() &&
		    interface["strides"].cast<std::vector<py::ssize_t>>() != std::vector<py::ssize_t>{2})
			throw py::value_error("CUDA action masks must be contiguous");
		auto data = interface["data"].cast<py::tuple>();
		auto address = data[0].cast<std::uintptr_t>();
		if (!address || address % alignof(std::uint16_t))
			throw py::value_error("CUDA action pointer must be non-null and uint16-aligned");
		const auto* pointer = reinterpret_cast<const std::uint16_t*>(address);
		cudaPointerAttributes attributes{};
		cuda_check(cudaPointerGetAttributes(&attributes, pointer));
		if ((attributes.type != cudaMemoryTypeDevice && attributes.type != cudaMemoryTypeManaged) ||
		    attributes.device != m_storage->device)
			throw py::value_error("CUDA actions must belong to the batch device");
		if (!interface.contains("stream") || interface["stream"].is_none()) {
			// Legacy CUDA interfaces cannot identify a non-default producer stream.
			cuda_check(cudaDeviceSynchronize());
		} else {
			auto stream = interface["stream"].cast<std::uintptr_t>();
			if (!stream) throw py::value_error("CUDA array stream zero is invalid");
			if (stream != 1) cuda_check(cudaStreamSynchronize(reinterpret_cast<cudaStream_t>(stream)));
		}
		run(pointer, nullptr);
		extract();
	}
	DeviceArray ram_device() {
		check_open();
		return {m_storage, m_ram, {py::ssize_t(m_count), 65536}};
	}
	DeviceArray frames_device() {
		check_open();
		return {m_storage, m_rgb, {py::ssize_t(m_count), 224, 320, 3}};
	}
	py::dict capture_state() {
		check_open();
		DeviceStorage scratch(m_storage->device);
		Machine* encoded;
		unsigned* errors;
		scratch.allocate(&encoded, std::size_t(m_count) * sizeof(Machine));
		scratch.allocate(&errors, m_count * sizeof(unsigned));
		cuda_check(cudaMemcpy(encoded, m_machines, std::size_t(m_count) * sizeof(Machine), cudaMemcpyDeviceToDevice));
		code_snapshot<<<(m_count + 31) / 32, 32>>>(encoded, m_machines, m_rom, m_pixels, errors, m_count, true);
		check_snapshot_errors(errors);
		auto host = std::unique_ptr<Machine[]>(new Machine[m_count]);
		cuda_check(cudaMemcpy(host.get(), encoded, std::size_t(m_count) * sizeof(Machine), cudaMemcpyDeviceToHost));
		py::dict fields;
		for (const auto& field : genesis_machine::snapshot_fields) {
			py::array_t<unsigned char> values({py::ssize_t(m_count), py::ssize_t(field.size)});
			for (unsigned i = 0; i < m_count; ++i)
				std::memcpy(values.mutable_data() + i * field.size,
				            reinterpret_cast<const unsigned char*>(host.get() + i) + field.offset, field.size);
			fields[field.name] = values;
		}
		py::array_t<std::uint16_t> pixels({py::ssize_t(m_count), py::ssize_t(313), py::ssize_t(320)});
		cuda_check(cudaMemcpy(pixels.mutable_data(), m_pixels, std::size_t(m_count) * 640 * 313, cudaMemcpyDeviceToHost));
		py::dict result;
		result["schema"] = genesis_snapshot_schema;
		result["num_envs"] = m_count;
		result["rom_sha256"] = m_rom_sha256;
		result["initial_state_sha256"] = m_state_sha256;
		result["fields"] = fields;
		result["pixels"] = pixels;
		return result;
	}
	void validate_state(py::dict state) { load_state(state, false); }
	void restore_state(py::dict state) { load_state(state, true); }
	py::array_t<unsigned char> ram() {
		check_open();
		py::array_t<unsigned char> result({py::ssize_t(m_count), py::ssize_t(65536)});
		cuda_check(cudaMemcpy(result.mutable_data(), m_ram, std::size_t(m_count) * 65536, cudaMemcpyDeviceToHost));
		return result;
	}
	py::array_t<unsigned char> render() {
		check_open();
		py::array_t<unsigned char> result({py::ssize_t(m_count), py::ssize_t(224), py::ssize_t(320), py::ssize_t(3)});
		cuda_check(cudaMemcpy(result.mutable_data(), m_rgb, std::size_t(m_count) * 224 * 320 * 3, cudaMemcpyDeviceToHost));
		return result;
	}
	py::array_t<unsigned> faults() {
		check_open();
		py::array_t<unsigned> result({py::ssize_t(m_count)}, {sizeof(unsigned)});
		cuda_check(cudaMemcpy(result.mutable_data(), m_faults, m_count * sizeof(unsigned), cudaMemcpyDeviceToHost));
		return result;
	}
	py::dict debug() {
		check_open();
		auto machine = std::unique_ptr<Machine>(new Machine);
		cuda_check(cudaMemcpy(machine.get(), m_machines, sizeof(Machine), cudaMemcpyDeviceToHost));
		py::dict result;
		result["state_bytes"] = sizeof(Machine);
		result["fault"] = machine->fault;
		result["address_errors"] = machine->address_error_count;
		result["pc"] = machine->m68k.pc;
		result["z80_pc"] = machine->Z80.pc.w.l;
		result["m68k_cycles"] = machine->m68k.cycles;
		result["z80_cycles"] = machine->Z80.cycles;
		result["v_counter"] = machine->v_counter;
		result["viewport"] = py::make_tuple(machine->bitmap.viewport.w, machine->bitmap.viewport.h);
		return result;
	}
private:
	void check_snapshot_errors(unsigned* device_errors) {
		cuda_check(cudaGetLastError());
		std::vector<unsigned> errors(m_count);
		cuda_check(cudaMemcpy(errors.data(), device_errors, errors.size() * sizeof(unsigned), cudaMemcpyDeviceToHost));
		if (std::any_of(errors.begin(), errors.end(), [](unsigned value) { return value != 0; }))
			throw py::value_error("Checkpoint contains invalid or unsupported pointer/callback encodings");
	}
	void load_state(py::dict state, bool restore) {
		check_open();
		if (!state.contains("rom_sha256") || state["rom_sha256"].cast<std::string>() != m_rom_sha256 ||
		    !state.contains("initial_state_sha256") || state["initial_state_sha256"].cast<std::string>() != m_state_sha256)
			throw py::value_error("Checkpoint ROM or initial state does not match");
		if (!state.contains("schema") || state["schema"].cast<std::string>() != genesis_snapshot_schema ||
		    !state.contains("num_envs") || state["num_envs"].cast<unsigned>() != m_count ||
		    !state.contains("fields") || !state.contains("pixels"))
			throw py::value_error("Checkpoint schema or batch size does not match");
		auto fields = state["fields"].cast<py::dict>();
		if (fields.size() != sizeof(genesis_machine::snapshot_fields) / sizeof(genesis_machine::snapshot_fields[0]))
			throw py::value_error("Checkpoint fields do not match this machine layout");
		auto host = std::unique_ptr<Machine[]>(new Machine[m_count]);
		std::memset(host.get(), 0, std::size_t(m_count) * sizeof(Machine));
		for (const auto& field : genesis_machine::snapshot_fields) {
			if (!fields.contains(field.name) || !py::isinstance<py::array>(fields[field.name]))
				throw py::value_error("Missing checkpoint array: " + std::string(field.name));
			auto values = fields[field.name].cast<py::array>();
			if (!values.dtype().equal(py::dtype::of<unsigned char>()) || !(values.flags() & py::array::c_style) ||
			    values.ndim() != 2 || values.shape(0) != m_count || values.shape(1) != py::ssize_t(field.size))
				throw py::value_error("Invalid checkpoint array: " + std::string(field.name));
			for (unsigned i = 0; i < m_count; ++i)
				std::memcpy(reinterpret_cast<unsigned char*>(host.get() + i) + field.offset,
				            static_cast<const unsigned char*>(values.data()) + i * field.size, field.size);
		}
		if (!py::isinstance<py::array>(state["pixels"])) throw py::value_error("Invalid checkpoint pixels");
		auto pixels = state["pixels"].cast<py::array>();
		if (!pixels.dtype().equal(py::dtype::of<std::uint16_t>()) || !(pixels.flags() & py::array::c_style) ||
		    pixels.ndim() != 3 || pixels.shape(0) != m_count || pixels.shape(1) != 313 || pixels.shape(2) != 320)
			throw py::value_error("Invalid checkpoint pixels");
		DeviceStorage scratch(m_storage->device);
		Machine* decoded;
		unsigned* errors;
		scratch.allocate(&decoded, std::size_t(m_count) * sizeof(Machine));
		scratch.allocate(&errors, m_count * sizeof(unsigned));
		cuda_check(cudaMemcpy(decoded, host.get(), std::size_t(m_count) * sizeof(Machine), cudaMemcpyHostToDevice));
		code_snapshot<<<(m_count + 31) / 32, 32>>>(decoded, m_machines, m_rom, m_pixels, errors, m_count, false);
		check_snapshot_errors(errors);
		if (restore) {
			cuda_check(cudaMemcpy(m_machines, decoded, std::size_t(m_count) * sizeof(Machine), cudaMemcpyDeviceToDevice));
			cuda_check(cudaMemcpy(m_pixels, pixels.data(), std::size_t(m_count) * 640 * 313, cudaMemcpyHostToDevice));
			extract();
		}
	}
	void check_open() {
		if (!m_machines) throw std::runtime_error("Batch is closed");
		int device;
		cuda_check(cudaGetDevice(&device));
		if (device != m_storage->device) throw std::runtime_error("Batch belongs to another CUDA device");
	}
	void initialize(const unsigned char* mask) {
		for (unsigned phase = 0; phase < 7; ++phase) {
			initialize_machines<<<(m_count + 31) / 32, 32>>>(m_machines, m_rom, m_rom_size, m_peripherals, m_pixels, m_state, m_count, phase, mask);
			cuda_check(cudaGetLastError());
		}
		cuda_check(cudaStreamSynchronize(nullptr));
	}
	void run(const std::uint16_t* actions, const unsigned char* mask) {
		step_machines<<<(m_count + m_execution_width - 1) / m_execution_width, m_execution_width>>>(
		    m_machines, actions, m_count, mask);
		cuda_check(cudaGetLastError());
	}
	void extract() {
		extract_machines<<<m_count, 256>>>(m_machines, reinterpret_cast<const std::uint16_t*>(m_pixels), m_ram, m_rgb, m_faults, m_count);
		cuda_check(cudaGetLastError());
		cuda_check(cudaStreamSynchronize(nullptr));
	}
	unsigned m_count, m_rom_size, m_peripherals;
	unsigned m_execution_width = 32;
	std::string m_rom_sha256, m_state_sha256;
	Machine* m_machines;
	unsigned char *m_rom, *m_pixels, *m_ram, *m_rgb;
	std::uint16_t* m_actions;
	unsigned* m_faults;
	unsigned char* m_state;
	unsigned char* m_mask;
	std::shared_ptr<DeviceStorage> m_storage;
};

void bind_whole_machine(py::module& module) {
	module.attr("game_backend_ready") = true;
	module.attr("machine_license") = genesis_machine_license;
	module.def("current_device", []() { int value; cuda_check(cudaGetDevice(&value)); return value; });
	module.def("device_count", []() { int value; cuda_check(cudaGetDeviceCount(&value)); return value; });
	py::class_<DeviceArray>(module, "MachineDeviceArray")
	    .def_property_readonly("__cuda_array_interface__", &DeviceArray::interface)
	    .def("__dlpack_device__", [](const DeviceArray& value) { return py::make_tuple(2, value.storage->device); });
	py::class_<MachineBatch>(module, "Batch")
	    .def(py::init<unsigned, py::bytes, py::bytes>())
	    .def("set_execution_width", &MachineBatch::set_execution_width)
	    .def("reset_envs", &MachineBatch::reset_envs, py::arg("mask").noconvert(), py::arg("advance") = true)
	    .def("step", &MachineBatch::step, py::arg("actions").noconvert())
	    .def("step_device", &MachineBatch::step_device)
	    .def("ram", &MachineBatch::ram)
	    .def("ram_device", &MachineBatch::ram_device)
	    .def("render", &MachineBatch::render)
	    .def("frames_device", &MachineBatch::frames_device)
	    .def("capture_state", &MachineBatch::capture_state)
	    .def("validate_state", &MachineBatch::validate_state)
	    .def("restore_state", &MachineBatch::restore_state)
	    .def("faults", &MachineBatch::faults)
	    .def("debug", &MachineBatch::debug)
	    .def("close", &MachineBatch::close);
}

#ifdef GENESIS_MACHINE_STANDALONE
PYBIND11_MODULE(_genesis_machine_cuda, module) { bind_whole_machine(module); }
#endif
