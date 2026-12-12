#include <cuda_runtime.h>
#include "gpu/batch_cuda.h"

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>

#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

#include "build/m68k_generated.h"
#include "build/z80_generated.h"
#include "build/license.h"

namespace py = pybind11;
using genesis_probe_m68k::M68k;
using genesis_probe_z80cpu::Tables;
using genesis_probe_z80cpu::Z80Cpu;

static void check(cudaError_t status) {
	if (status != cudaSuccess) {
		throw std::runtime_error(std::string("Genesis CPU CUDA probe: ") + cudaGetErrorString(status));
	}
}

template <typename T> class DeviceBuffer {
public:
	explicit DeviceBuffer(std::size_t count) : m_count(count), m_data(nullptr) {
		check(cudaMalloc(reinterpret_cast<void**>(&m_data), count * sizeof(T)));
	}
	~DeviceBuffer() {
		if (m_data) {
			cudaFree(m_data);
		}
	}
	DeviceBuffer(const DeviceBuffer&) = delete;
	DeviceBuffer& operator=(const DeviceBuffer&) = delete;
	T* data() { return m_data; }
	void upload(const T* source) {
		check(cudaMemcpy(m_data, source, m_count * sizeof(T), cudaMemcpyHostToDevice));
	}
	void download(T* target) {
		check(cudaMemcpy(target, m_data, m_count * sizeof(T), cudaMemcpyDeviceToHost));
	}

private:
	std::size_t m_count;
	T* m_data;
};

__global__ void run_m68k(M68k* states, std::uint8_t* memory, const std::uint8_t* rom,
                         unsigned count, unsigned cycles) {
	unsigned index = blockIdx.x * blockDim.x + threadIdx.x;
	if (index < count) {
		M68k& cpu = states[index];
		cpu.rom = rom;
		cpu.ram = memory + std::size_t(index) * 65536;
		cpu.m68k_run(cycles);
	}
}

__global__ void run_z80(Z80Cpu* states, std::uint8_t* memory, Tables* tables,
                       unsigned count, unsigned cycles) {
	unsigned index = blockIdx.x * blockDim.x + threadIdx.x;
	if (index < count) {
		Z80Cpu& cpu = states[index];
		cpu.ram = memory + std::size_t(index) * 8192;
		cpu.tables = tables;
		cpu.configure_tables();
		cpu.z80_run(cycles);
	}
}

template <typename T> using Array = py::array_t<T, py::array::c_style>;

static std::size_t validate(const Array<std::uint8_t>& ram,
                            const Array<std::uint32_t>& registers, std::size_t ram_size,
                            std::size_t register_count, unsigned cycles,
                            const std::string& backend) {
	if (ram.ndim() != 2 || ram.shape(1) != static_cast<py::ssize_t>(ram_size)) {
		throw py::value_error("RAM must be a C-contiguous uint8 array of shape (N, RAM size)");
	}
	if (ram.shape(0) < 1 || ram.shape(0) > 4096) {
		throw py::value_error("The CPU feasibility probe supports 1 through 4096 instances");
	}
	if (registers.ndim() != 2 || registers.shape(0) != ram.shape(0) ||
	    registers.shape(1) != static_cast<py::ssize_t>(register_count)) {
		throw py::value_error("Registers have the wrong batch or register dimension");
	}
	if (!cycles || cycles > 1000000) {
		throw py::value_error("master_cycles must be between 1 and 1000000");
	}
	if (backend != "cuda" && backend != "host") {
		throw py::value_error("backend must be 'cuda' or explicit diagnostic 'host'");
	}
	return static_cast<std::size_t>(ram.shape(0));
}

template <typename Cpu>
static py::dict result(const std::vector<Cpu>& states, Array<std::uint8_t> memory,
                       Array<std::uint32_t> registers) {
	const auto count = static_cast<py::ssize_t>(states.size());
	Array<std::uint32_t> faults({count}, {sizeof(std::uint32_t)});
	Array<std::uint32_t> addresses({count}, {sizeof(std::uint32_t)});
	Array<std::uint32_t> cycles({count}, {sizeof(std::uint32_t)});
	for (py::ssize_t i = 0; i < count; ++i) {
		faults.mutable_data()[i] = states[i].fault;
		addresses.mutable_data()[i] = states[i].fault_address;
	}
	py::dict output;
	output["ram"] = std::move(memory);
	output["registers"] = std::move(registers);
	output["faults"] = std::move(faults);
	output["fault_addresses"] = std::move(addresses);
	output["cycles"] = std::move(cycles);
	return output;
}

static py::dict probe_m68k(py::bytes rom_input, const Array<std::uint8_t>& ram_input,
                          const Array<std::uint32_t>& registers_input, unsigned budget,
                          const std::string& backend, unsigned irq) {
	const std::size_t count = validate(ram_input, registers_input, 65536, 22, budget, backend);
	const std::string rom = rom_input;
	if (rom.empty() || rom.size() > 0x400000 || (rom.size() & 1)) {
		throw py::value_error("The diagnostic ROM must contain an even 2 through 4194304 bytes");
	}
	if (irq > 7) {
		throw py::value_error("irq_level must be between 0 and 7");
	}
	Array<std::uint8_t> memory({static_cast<py::ssize_t>(count), py::ssize_t(65536)});
	Array<std::uint32_t> registers({static_cast<py::ssize_t>(count), py::ssize_t(22)});
	std::memcpy(memory.mutable_data(), ram_input.data(), count * 65536);
	std::vector<M68k> states(count);
	for (std::size_t i = 0; i < count; ++i) {
		M68k& cpu = states[i];
		cpu.rom = reinterpret_cast<const std::uint8_t*>(rom.data());
		cpu.rom_size = rom.size();
		cpu.ram = memory.mutable_data() + i * 65536;
		cpu.m68k_init();
		const std::uint32_t* source = registers_input.data() + i * 22;
		cpu.m68k_set_reg(genesis_probe_m68k::M68K_REG_SR, source[17]);
		for (unsigned reg = 0; reg < 22; ++reg) {
			if (reg != 17) {
				cpu.m68k_set_reg(static_cast<genesis_probe_m68k::m68k_register_t>(reg), source[reg]);
			}
		}
		cpu.m68k_set_irq(irq);
	}
	{
		py::gil_scoped_release release;
		if (backend == "cuda") {
			DeviceBuffer<M68k> device_states(count);
			DeviceBuffer<std::uint8_t> device_memory(count * 65536), device_rom(rom.size());
			device_states.upload(states.data());
			device_memory.upload(memory.data());
			device_rom.upload(reinterpret_cast<const std::uint8_t*>(rom.data()));
			run_m68k<<<(count + 31) / 32, 32>>>(device_states.data(), device_memory.data(),
			                                      device_rom.data(), count, budget);
			check(cudaGetLastError());
			check(cudaDeviceSynchronize());
			device_states.download(states.data());
			device_memory.download(memory.mutable_data());
		} else {
			for (M68k& cpu : states) {
				cpu.m68k_run(budget);
			}
		}
	}
	for (std::size_t i = 0; i < count; ++i) {
		for (unsigned reg = 0; reg < 22; ++reg) {
			registers.mutable_data()[i * 22 + reg] =
			    states[i].m68k_get_reg(static_cast<genesis_probe_m68k::m68k_register_t>(reg));
		}
	}
	py::dict output = result(states, std::move(memory), std::move(registers));
	auto cycles = output["cycles"].cast<Array<std::uint32_t>>();
	for (std::size_t i = 0; i < count; ++i) {
		cycles.mutable_data()[i] = states[i].m68k.cycles;
	}
	return output;
}

static void import_z80(Z80Cpu& cpu, const std::uint32_t* registers) {
	auto& state = cpu.Z80;
	genesis_probe_z80cpu::PAIR* pairs[] = {
	    &state.pc, &state.sp, &state.af, &state.bc, &state.de, &state.hl, &state.ix,
	    &state.iy, &state.wz, &state.af2, &state.bc2, &state.de2, &state.hl2};
	for (unsigned i = 0; i < 13; ++i) {
		pairs[i]->d = registers[i] & 0xffff;
	}
	std::uint8_t* bytes[] = {&state.r,         &state.r2,          &state.iff1,
	                        &state.iff2,      &state.halt,        &state.im,
	                        &state.i,         &state.irq_state,   &state.after_ei,
	                        &state.nmi_state, &state.nmi_pending};
	for (unsigned i = 0; i < 11; ++i) {
		*bytes[i] = registers[i + 13];
	}
}

static void export_z80(const Z80Cpu& cpu, std::uint32_t* registers) {
	const auto& state = cpu.Z80;
	const genesis_probe_z80cpu::PAIR* pairs[] = {
	    &state.pc, &state.sp, &state.af, &state.bc, &state.de, &state.hl, &state.ix,
	    &state.iy, &state.wz, &state.af2, &state.bc2, &state.de2, &state.hl2};
	for (unsigned i = 0; i < 13; ++i) {
		registers[i] = pairs[i]->d;
	}
	const std::uint8_t* bytes[] = {&state.r,         &state.r2,          &state.iff1,
	                              &state.iff2,      &state.halt,        &state.im,
	                              &state.i,         &state.irq_state,   &state.after_ei,
	                              &state.nmi_state, &state.nmi_pending};
	for (unsigned i = 0; i < 11; ++i) {
		registers[i + 13] = *bytes[i];
	}
}

static py::dict probe_z80(const Array<std::uint8_t>& ram_input,
                         const Array<std::uint32_t>& registers_input, unsigned budget,
                         const std::string& backend) {
	const std::size_t count = validate(ram_input, registers_input, 8192, 24, budget, backend);
	Array<std::uint8_t> memory({static_cast<py::ssize_t>(count), py::ssize_t(8192)});
	Array<std::uint32_t> registers({static_cast<py::ssize_t>(count), py::ssize_t(24)});
	std::memcpy(memory.mutable_data(), ram_input.data(), count * 8192);
	std::vector<Z80Cpu> states(count);
	Tables tables{};
	Z80Cpu initializer{};
	initializer.tables = &tables;
	initializer.z80_init(nullptr, nullptr);
	for (std::size_t i = 0; i < count; ++i) {
		Z80Cpu& cpu = states[i];
		cpu.ram = memory.mutable_data() + i * 8192;
		cpu.tables = &tables;
		cpu.irq_vector = 0xff;
		cpu.configure_tables();
		import_z80(cpu, registers_input.data() + i * 24);
	}
	{
		py::gil_scoped_release release;
		if (backend == "cuda") {
			DeviceBuffer<Z80Cpu> device_states(count);
			DeviceBuffer<std::uint8_t> device_memory(count * 8192);
			DeviceBuffer<Tables> device_tables(1);
			device_states.upload(states.data());
			device_memory.upload(memory.data());
			device_tables.upload(&tables);
			run_z80<<<(count + 31) / 32, 32>>>(device_states.data(), device_memory.data(),
			                                     device_tables.data(), count, budget);
			check(cudaGetLastError());
			check(cudaDeviceSynchronize());
			device_states.download(states.data());
			device_memory.download(memory.mutable_data());
		} else {
			for (Z80Cpu& cpu : states) {
				cpu.z80_run(budget);
			}
		}
	}
	for (std::size_t i = 0; i < count; ++i) {
		export_z80(states[i], registers.mutable_data() + i * 24);
	}
	py::dict output = result(states, std::move(memory), std::move(registers));
	auto cycles = output["cycles"].cast<Array<std::uint32_t>>();
	for (std::size_t i = 0; i < count; ++i) {
		cycles.mutable_data()[i] = states[i].Z80.cycles;
	}
	return output;
}

#ifdef GENESIS_WHOLE_MACHINE
void bind_whole_machine(py::module& module);
#endif

PYBIND11_MODULE(_genesis_cuda, module) {
	module.doc() = "Non-commercial Genesis Plus GX CPU feasibility probe; NOT a Genesis game backend";
	module.attr("game_backend_ready") = false;
	module.attr("unavailability_reason") =
	    "Genesis CPU feasibility only: VDP/rendering, bus arbitration, sound timing "
	    "and complete legacy state import are not implemented or qualified";
	module.attr("license") = genesis_license;
	module.attr("source_tree") = "f62e1f72959a56555c62c368872e39b628d577b0";
	module.def("probe_m68k", &probe_m68k, py::arg("rom"), py::arg("ram").noconvert(),
	           py::arg("registers").noconvert(), py::arg("master_cycles"),
	           py::arg("backend") = "cuda", py::arg("irq_level") = 0);
	module.def("probe_z80", &probe_z80, py::arg("ram").noconvert(),
	           py::arg("registers").noconvert(), py::arg("master_cycles"),
	           py::arg("backend") = "cuda");
	module.def("device_info", []() {
		int device;
		check(cudaGetDevice(&device));
		cudaDeviceProp properties{};
		check(cudaGetDeviceProperties(&properties, device));
		py::dict info;
		info["name"] = properties.name;
		info["compute_capability"] = py::make_tuple(properties.major, properties.minor);
		info["m68k_state_bytes"] = sizeof(M68k);
		info["z80_state_bytes"] = sizeof(Z80Cpu);
		info["z80_shared_table_bytes"] = sizeof(Tables);
		return info;
	});
#ifdef GENESIS_WHOLE_MACHINE
	bind_whole_machine(module);
	module.doc() = "Non-commercial Genesis Plus GX CUDA machine and independent CPU diagnostics";
	module.attr("unavailability_reason") = "";
#else
	Retro::Gpu::bindGpuAbi(module);
#endif
}
