#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>

#include <cstring>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include "build/machine_generated.h"

namespace py = pybind11;
using fceumm_machine::Machine;

class HostMachine {
public:
	HostMachine(py::bytes rom, py::bytes state)
		: m_machine(new Machine())
		, m_rom(65536 + 32768 + 8192) {
		std::string bytes = rom;
		if (bytes.size() < 16 || bytes.compare(0, 4, "NES\x1a") ||
			(bytes[4] != 1 && bytes[4] != 2) || bytes[5] != 1 || (bytes[6] & 0xfe) || bytes[7] || bytes[9])
			throw py::value_error("Only NTSC NROM with CHR ROM is supported");
		const unsigned prg_size = static_cast<unsigned char>(bytes[4]) * 16384;
		if (bytes.size() != 16 + prg_size + 8192)
			throw py::value_error("Invalid NROM size");
		std::memcpy(m_rom.data() + 65536, bytes.data() + 16, bytes.size() - 16);
		m_machine->configure(m_rom.data() + 65536, prg_size,
			m_rom.data() + 65536 + prg_size, bytes[6] & 1);
		std::string legacy = state;
		m_machine->load_legacy(reinterpret_cast<const unsigned char*>(legacy.data()), legacy.size());
		check();
	}
	void step(unsigned char action) {
		m_machine->advance(action);
		check();
	}
	py::array_t<unsigned char> ram() const {
		py::array_t<unsigned char> result({ 2048 }, { 1 });
		std::memcpy(result.mutable_data(), m_machine->RAM, 2048);
		return result;
	}
	py::array_t<unsigned char> pixels() const {
		py::array_t<unsigned char> result({ 240, 256 }, { 256, 1 });
		std::memcpy(result.mutable_data(), m_machine->framebuffer, 240 * 256);
		return result;
	}
	py::array_t<unsigned char> render() const {
		py::array_t<unsigned char> result({ 240, 256, 3 }, { 256 * 3, 3, 1 });
		for (unsigned i = 0; i < 240 * 256; ++i)
			std::memcpy(result.mutable_data() + i * 3,
				m_machine->rgb_palette + m_machine->framebuffer[i] * 3, 3);
		return result;
	}
	py::dict fields() const {
		py::dict result;
		for (const auto& field : fceumm_machine::snapshot_fields)
			result[field.name] = py::bytes(reinterpret_cast<const char*>(m_machine.get()) + field.offset, field.size);
		return result;
	}

private:
	void check() const {
		if (m_machine->fault)
			throw std::runtime_error("FCEUmm fault " + std::to_string(m_machine->fault));
	}
	std::unique_ptr<Machine> m_machine;
	std::vector<unsigned char> m_rom;
};

PYBIND11_MODULE(_nes_fceumm_host, module) {
	py::class_<HostMachine>(module, "Machine")
		.def(py::init<py::bytes, py::bytes>(), py::arg("rom"), py::arg("state") = py::bytes())
		.def("step", &HostMachine::step)
		.def("ram", &HostMachine::ram)
		.def("pixels", &HostMachine::pixels)
		.def("render", &HostMachine::render)
		.def("fields", &HostMachine::fields);
}
