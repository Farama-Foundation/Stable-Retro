// Host build of the same Stella adaptation used by the CUDA frame kernel.
#include "legacy_state.h"
#include "cartridge.h"
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <memory>

namespace py = pybind11;
namespace Atari2600 {
class HostMachine {
	std::string rom;
	const Cartridge& cartridge;
	State state;
	Tables tables{};

public:
	HostMachine(py::bytes cart, py::bytes legacy)
		: rom(cart)
		, cartridge(qualifiedCartridge(rom.size(),
			  py::module_::import("hashlib").attr("sha1")(cart).attr("hexdigest")().cast<std::string>(),
			  py::module_::import("hashlib").attr("sha256")(legacy).attr("hexdigest")().cast<std::string>())) {
		state = importState(legacy, cartridge.stateTag);
		tables.computeAllTables();
		tables.buildPriority();
	}
	void step(uint16_t mask) {
		Machine{ state, tables, reinterpret_cast<const uint8_t*>(rom.data()), cartridge.size - 1, cartridge.controller }.frame(mask);
		if (state.fault)
			throw std::runtime_error("Stella frame fault");
	}
	py::bytes ram() const { return py::bytes(reinterpret_cast<const char*>(state.myRAM), 128); }
	py::array_t<uint8_t> render() const {
		py::array_t<uint8_t> result({ 210, 160, 3 });
		auto* out = result.mutable_data();
		for (int i = 0; i < 210 * 160; ++i) {
			const unsigned c = tables.palette[state.pixels[state.front][34 * 160 + i]];
			*out++ = c >> 16;
			*out++ = c >> 8;
			*out++ = c;
		}
		return result;
	}
};
PYBIND11_MODULE(_stella_reference, m) {
	py::class_<HostMachine>(m, "Machine")
		.def(py::init<py::bytes, py::bytes>())
		.def("step", &HostMachine::step)
		.def("ram", &HostMachine::ram)
		.def("render", &HostMachine::render);
}
}
