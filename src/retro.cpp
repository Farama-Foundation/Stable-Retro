#include <cmath>
#ifdef _WIN32
// pyconfig.h doesn't seem to like hypot, so we need to work around it.
namespace std {
template<typename T>
static inline T _hypot(T x, T y) {
	return hypot(x, y);
}
}
#endif
#include <pybind11/pybind11.h>
#include <pybind11/numpy.h>
#include <pybind11/stl.h>

#include "coreinfo.h"
#include "data.h"
#include "emulator.h"
#include "imageops.h"
#include "memory.h"
#include "search.h"
#include "script.h"
#include "movie.h"
#include "movie-bk2.h"

#include <cstring>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace py = pybind11;

using std::string;
using namespace Retro;

struct PyGameData;
struct PyRetroEmulator {
	Retro::Emulator m_re;
	int m_cheats = 0;
	// A standalone emulator has no RetroEnv action space to enforce.
	unsigned m_players = 0;
	unsigned m_analogSticks = 0;

	PyRetroEmulator(const string& rom_path) {
		if (Emulator::isLoaded()) {
			throw std::runtime_error("Cannot create multiple emulator instances per process, make sure to call env.close() on each environment before creating a new one");
		}
		if (!m_re.loadRom(rom_path.c_str())) {
			throw std::runtime_error("Could not load ROM");
		}
		m_re.run(); // otherwise you get a segfault when you try to get screen for the first time
	}

	PyRetroEmulator(const string& rom_path, unsigned players, unsigned analogSticks)
		: PyRetroEmulator(rom_path) {
		if (!players || players > MAX_PLAYERS || analogSticks > 2) {
			throw std::invalid_argument("invalid player or stick count");
		}
		m_players = players;
		m_analogSticks = analogSticks;
	}

	void step() {
		m_re.run();
	}

	void reset() {
		m_re.reset();
	}

	py::bytes getState() {
		size_t size = m_re.serializeSize();
		py::bytes bytes(NULL, size);
		char* data = PyBytes_AsString(bytes.ptr());
		// Some cores leave unused bytes in their fixed-size state buffers.
		std::memset(data, 0, size);
		if (!m_re.serialize(data, size)) {
			throw std::runtime_error("Could not serialize emulator state");
		}
		return bytes;
	}

	bool setState(py::bytes o) {
		return m_re.unserialize(PyBytes_AsString(o.ptr()), PyBytes_Size(o.ptr()));
	}

	py::array_t<uint8_t> getScreen() {
		long w = m_re.getImageWidth();
		long h = m_re.getImageHeight();
		py::array_t<uint8_t> arr({ { h, w, 3 } });
		uint8_t* data = arr.mutable_data();
		Image out(Image::Format::RGB888, data, w, h, w);
		const void* img = m_re.getImageData();
		if (!img) {
			const int flags = m_re.audioVideoEnable();
			if (flags >= 0 && !(flags & 1)) {
				throw std::runtime_error("No frame is available while video is disabled. Enable video and step first.");
			}
			// Some cores (notably N64) can take a number of frames before the first CPU framebuffer is produced.
			for (int i = 0; i < 180 && !img; ++i) {
				m_re.run();
				img = m_re.getImageData();
			}
		}
		if (!img) {
			throw std::runtime_error(
				"Core did not provide a CPU framebuffer. "
				"This usually means the core is using hardware rendering, which stable-retro can't capture yet. "
				"For N64/parallel_n64, try forcing a software renderer (parallel-n64-gfxplugin=angrylion).");
		}
		Image::Format format;
		if (m_re.getImageDepth() == 16) {
			format = Image::Format::RGB565;
		} else if (m_re.getImageDepth() == 32) {
			format = Image::Format::RGBX888;
		} else {
			throw std::runtime_error("Unsupported image depth from core");
		}
		Image in(format, img, w, h, m_re.getImagePitch());
		in.copyTo(&out);
		return arr;
	}

	double getScreenRate() {
		return m_re.getFrameRate();
	}

	py::array_t<int16_t> getAudio() {
		py::array_t<int16_t> arr(py::array::ShapeContainer{ m_re.getAudioSamples(), 2 });
		if (arr.size()) {
			memcpy(arr.mutable_data(), m_re.getAudioData(), static_cast<size_t>(arr.size()) * sizeof(int16_t));
		}
		return arr;
	}

	double getAudioRate() {
		return m_re.getAudioRate();
	}

	py::tuple getResolution() {
		return py::make_tuple(m_re.getImageWidth(), m_re.getImageHeight());
	}

	int getRotation() const {
		return m_re.getRotation();
	}

	void setButtonMask(const py::array_t<uint8_t>& mask, unsigned player) {
		if (mask.ndim() != 1 || !(mask.flags() & py::array::c_style)) {
			throw std::invalid_argument("button mask must be a contiguous vector");
		}
		if (mask.size() > N_BUTTONS) {
			throw std::runtime_error("mask.size() > N_BUTTONS");
		}
		if (player >= MAX_PLAYERS) {
			throw std::runtime_error("player >= MAX_PLAYERS");
		}
		for (int key = 0; key < N_BUTTONS; ++key) {
			m_re.setKey(player, key, key < mask.size() && mask.data()[key]);
		}
	}

	void addCheat(const string& code) {
		m_re.setCheat(m_cheats, true, code.c_str());
		++m_cheats;
	}

	void clearCheats() {
		m_re.clearCheats();
		m_cheats = 0;
	}

	void configureData(PyGameData& data);
	static bool loadCoreInfo(const string& json) {
		return Retro::loadCoreInfo(json);
	}
};

struct PyMemoryView {
	Retro::AddressSpace& m_mem;
	PyMemoryView(Retro::AddressSpace& mem)
		: m_mem(mem) {
	}

	int64_t extract(size_t address, const string& type) {
		return m_mem[Variable{ type, address }];
	}

	void assign(size_t address, const string& type, int64_t value) {
		m_mem[Variable{ type, address }] = value;
	}

	void setitem(const py::dict& item, int64_t value) {
		return assign(py::int_(item["address"]), py::str(item["type"]), value);
	}

	int64_t getitem(const py::dict& item) {
		return extract(py::int_(item["address"]), py::str(item["type"]));
	}

	py::dict blocks() {
		py::dict obj;
		for (const auto& iter : m_mem.blocks()) {
			obj[py::int_(iter.first)] = py::bytes(static_cast<const char*>(iter.second.offset(0)), iter.second.size());
		}
		return obj;
	}
};

struct PySearch {
	PySearch(py::handle types) {
		if (!types.is_none()) {
			std::vector<Retro::DataType> dtypes;
			for (const auto& type : types) {
				dtypes.emplace_back(py::str(type));
			}
			m_owned = std::make_unique<Retro::Search>(dtypes);
		} else {
			m_owned = std::make_unique<Retro::Search>();
		}
	}

	PySearch(const std::shared_ptr<PyGameData>& owner, const string& name)
		: m_owner(owner)
		, m_name(name) {
	}

	size_t numResults() const {
		return search().numResults();
	}

	bool hasUniqueResult() const {
		return search().hasUniqueResult();
	}

	py::dict uniqueResult() const {
		TypedSearchResult result = search().uniqueResult();
		py::dict obj;
		obj["address"] = result.address;
		obj["type"] = result.type.type;
		return obj;
	}

	py::tuple resultAt(size_t index) const {
		const auto result = search().resultAt(index);
		return py::make_tuple(py::make_tuple(result.address, result.mult, result.div, result.bias), py::str(result.type.type));
	}

	py::list typedResults() const {
		// The native results already arrive in address/conversion order.
		// Only collect the types for one output tuple at a time.
		py::list results;
		SearchResult key{};
		std::unordered_set<DataType> types;
		auto flush = [&]() {
			py::list names;
			for (const auto& type : types) {
				names.append(py::str(type.type));
			}
			results.append(py::make_tuple(py::make_tuple(key.address, key.mult, key.div, key.bias), names));
			types.clear();
		};
		search().forEachResult([&](const TypedSearchResult& result) {
			if (!types.empty() && key != result) {
				flush();
			}
			key = result;
			types.emplace(result.type);
		});
		if (!types.empty()) {
			flush();
		}
		return results;
	}

private:
	const Retro::Search& search() const;

	std::unique_ptr<Retro::Search> m_owned;
	std::shared_ptr<PyGameData> m_owner;
	string m_name;
};

struct PyGameData : std::enable_shared_from_this<PyGameData> {
	Retro::GameData m_data;
	Retro::Scenario m_scen{ m_data };
	py::weakref m_emulator;

	bool load(py::handle data = py::none(), py::handle scen = py::none()) {
		ScriptContext::reset();

		bool success = true;
		if (!data.is_none()) {
			success = success && m_data.load(py::str(data));
		}
		if (!scen.is_none()) {
			success = success && m_scen.load(py::str(scen));
		}
		return success;
	}

	bool save(py::handle data = py::none(), py::handle scen = py::none()) {
		bool success = true;
		if (!data.is_none()) {
			success = success && m_data.save(py::str(data));
		}
		if (!scen.is_none()) {
			success = success && m_scen.save(py::str(scen));
		}
		return success;
	}

	void reset() {
		m_scen.restart();
		m_scen.reloadScripts();
	}

	uint16_t filterAction(uint16_t action) const {
		return m_scen.filterAction(action);
	}

	py::list validActions() const {
		py::list outer;
		for (const auto& action : m_scen.validActions()) {
			py::list inner;
			for (const auto& act : action.second) {
				inner.append(act);
			}
			outer.append(inner);
		}
		return outer;
	}

	void updateRam(bool updateScenario) {
		m_data.updateRam();
		if (updateScenario) {
			m_scen.update();
		}
	}

	py::object lookupValue(const py::str& name) const {
		try {
			Variant data = m_data.lookupValue(name);
			switch (data.type()) {
			case Variant::Type::BOOL:
				return static_cast<py::bool_>(data);
			case Variant::Type::INT:
				return static_cast<py::int_>(static_cast<int64_t>(data));
			case Variant::Type::FLOAT:
				return static_cast<py::float_>(static_cast<double>(data));
			case Variant::Type::VOID:
				return py::none();
			}
		} catch (std::invalid_argument e) {
			throw pybind11::key_error(e.what());
		}
	}

	py::object setValue(const py::str& name, py::object value) {
		if (py::isinstance<py::bool_>(value)) {
			m_data.setValue(name, Variant(static_cast<bool>(py::bool_(value))));
		}
		if (py::isinstance<py::int_>(value)) {
			m_data.setValue(name, Variant(static_cast<int64_t>(py::int_(value))));
		}
		if (py::isinstance<py::float_>(value)) {
			m_data.setValue(name, Variant(static_cast<double>(py::float_(value))));
		}
		if (value.is_none()) {
			m_data.setValue(name, Variant());
		}
		return value;
	}

	py::dict lookupAll() const {
		py::dict data;
		for (const auto& var : m_data.lookupAll()) {
			data[py::str(var.first)] = var.second;
		}
		return data;
	}

	py::dict getVariable(const py::str& name) const {
		py::dict obj;
		Retro::Variable var = m_data.getVariable(name);
		obj["address"] = var.address;
		obj["type"] = var.type.type;
		return obj;
	}

	void setVariable(const py::str& name, const py::dict& obj) {
		Retro::Variable var{ string(py::str(obj["type"])), py::int_(obj["address"]) };
		m_data.setVariable(name, var);
	}

	void removeVariable(const py::str& name) {
		m_data.removeVariable(name);
	}

	py::dict listVariables() {
		const auto& vars = m_data.listVariables();
		py::dict vdict;
		for (const auto& var : vars) {
			const auto& v = var.second;
			vdict[py::str(var.first)] = py::dict(py::arg("address") = v.address, py::arg("type") = v.type.type);
		}
		return vdict;
	}

	float currentReward(unsigned player = 0) const {
		return m_scen.currentReward(player);
	}

	float totalReward(unsigned player = 0) const {
		return m_scen.totalReward(player);
	}

	bool isDone() const {
		return m_scen.isDone();
	}

	py::tuple cropInfo(unsigned player = 0) {
		size_t x = 0;
		size_t y = 0;
		size_t width = 0;
		size_t height = 0;
		m_scen.getCrop(&x, &y, &width, &height, player);
		return py::make_tuple(x, y, width, height);
	}

	PyMemoryView memory() {
		return PyMemoryView(m_data.addressSpace());
	}

	void checkSearchMemory() const {
		// Results belong to GameData, but a new scan needs live emulator RAM.
		if (m_emulator && m_emulator().is_none()) {
			throw std::runtime_error("Cannot search RAM after the emulator has closed");
		}
	}

	void search(const py::str& name, int64_t value) {
		checkSearchMemory();
		m_data.search(name, value);
	}

	void deltaSearch(const py::str& name, const py::str& op, int64_t ref) {
		checkSearchMemory();
		m_data.deltaSearch(name, Retro::Scenario::op(op), ref);
	}

	const Retro::Search& requireSearch(const string& name) {
		auto* search = m_data.getSearch(name);
		if (!search) {
			throw py::key_error(name);
		}
		return *search;
	}

	PySearch getSearch(const string& name) {
		requireSearch(name);
		return PySearch(shared_from_this(), name);
	}

	void removeSearch(const py::str& name) {
		m_data.removeSearch(name);
	}

	py::dict listSearches() {
		const auto& names = m_data.listSearches();
		py::dict searches;
		for (const auto& name : names) {
			searches[py::str(name)] = PySearch(shared_from_this(), name);
		}
		return searches;
	}
};

const Retro::Search& PySearch::search() const {
	// A named search can be removed and recreated while Python holds this handle.
	return m_owned ? *m_owned : m_owner->requireSearch(m_name);
}

void PyRetroEmulator::configureData(PyGameData& data) {
	m_re.configureData(&data.m_data);
	data.m_emulator = py::weakref(py::cast(this, py::return_value_policy::reference));
}

struct PyMovie {
	std::unique_ptr<Retro::Movie> m_movie;
	bool recording = false;
	PyMovie(const py::str& name, bool record, unsigned players) {
		if (players < 1 || players > MAX_PLAYERS) {
			throw std::invalid_argument("movie players must be in 1..4");
		}
		recording = record;
		if (record) {
			m_movie = std::make_unique<MovieBK2>(name, true, players);
		} else {
			m_movie = Movie::load(name);
		}
		if (!m_movie) {
			throw std::runtime_error("Could not load movie");
		}
	}

	void configure(const py::str& name, const PyRetroEmulator& emu) {
		if (recording) {
			static_cast<MovieBK2*>(m_movie.get())->setGameName(name);
			static_cast<MovieBK2*>(m_movie.get())->loadKeymap(emu.m_re.core());
		}
	}

	py::str getGameName() const {
		return m_movie->getGameName();
	}

	bool step(bool frameAdvance) {
		if (recording) {
			m_movie->setFrameAdvance(frameAdvance);
		}
		return m_movie->step();
	}

	bool isFrameAdvance() const {
		return m_movie->isFrameAdvance();
	}

	bool startsWithReset() const {
		return m_movie->startsWithReset();
	}

	void close() {
		m_movie->close();
	}

	unsigned players() {
		return m_movie->players();
	}

	bool getKey(int key, unsigned player = 0) {
		return m_movie->getKey(key, player);
	}

	void setKey(int key, bool set, unsigned player = 0) {
		return m_movie->setKey(key, set, player);
	}

	py::bytes getState() {
		std::vector<uint8_t> data;
		m_movie->getState(&data);
		return py::bytes(reinterpret_cast<const char*>(data.data()), data.size());
	}

	void setState(py::bytes data, bool startsWithReset) {
		if (recording) {
			static_cast<MovieBK2*>(m_movie.get())->setStartsWithReset(startsWithReset);
		}
		m_movie->setState(reinterpret_cast<uint8_t*>(PyBytes_AsString(data.ptr())), PyBytes_Size(data.ptr()));
	}
};

py::str corePath(py::handle hint = py::none()) {
	return Retro::corePath(py::str(hint));
}

py::str dataPath(py::handle hint = py::none()) {
	return Retro::GameData::dataPath(py::str(hint));
}

PYBIND11_MODULE(_retro, m) {
	m.doc() = "libretro bindings";

	py::class_<PyRetroEmulator>(m, "RetroEmulator")
		.def(py::init<const string&>())
		.def(py::init<const string&, unsigned, unsigned>(), py::arg("rom_path"), py::kw_only(),
			py::arg("players"), py::arg("analog_sticks"))
		.def_property_readonly_static("max_players", [](const py::object&) { return MAX_PLAYERS; })
		.def_property_readonly("controller_devices", [](const PyRetroEmulator& em) { return em.m_re.controllerDevices(); })
		.def("set_controller_port_device", [](PyRetroEmulator& em, unsigned port, unsigned device) {
			if (port < em.m_players && em.m_analogSticks && device != RETRO_DEVICE_JOYPAD) {
				throw std::invalid_argument("Experimental analog input requires the standard joypad (device 1) on each active port");
			}
			em.m_re.setControllerPortDevice(port, device); }, py::arg("port"), py::arg("device"))
		.def("set_av_enable", [](PyRetroEmulator& em, bool video, bool audio) {
			// Bit 2 (fast savestates) is always set: while the request is unanswered, FBNeo assumes all
			// bits are set, so this keeps its savestates exactly as they are without the switch.
			em.m_re.setAudioVideoEnable((video ? 1 : 0) | (audio ? 2 : 0) | 4); }, py::arg("video") = true, py::arg("audio") = true, "Answer the libretro GET_AUDIO_VIDEO_ENABLE request. Cores that read it may skip rendering "
																																	 "(video=False) or skip handing out audio (audio=False); emulation is unchanged.")
		.def("reset_av_enable", [](PyRetroEmulator& em) { em.m_re.setAudioVideoEnable(-1); }, "Leave GET_AUDIO_VIDEO_ENABLE unanswered again (the default).")
		.def_property_readonly("av_enable", [](const PyRetroEmulator& em) -> py::object {
			int f = em.m_re.audioVideoEnable();
			if (f < 0) {
				return py::none();
			}
			return py::int_(f); })
		.def("step", &PyRetroEmulator::step)
		.def("reset", &PyRetroEmulator::reset)
		.def("set_button_mask", &PyRetroEmulator::setButtonMask, py::arg("mask"), py::arg("player") = 0)
		.def("set_analog_stick", [](PyRetroEmulator& em, double x, double y, unsigned stick, unsigned player) {
			// Hidden inputs would survive neutral actions and be omitted from BK2.
			if (em.m_players) {
				if (!em.m_analogSticks) {
					throw std::invalid_argument("Experimental stick input requires analog=True");
				}
				if (player >= em.m_players || stick >= em.m_analogSticks) {
					throw std::out_of_range("player or stick outside the environment action space");
				}
			}
			em.m_re.setAnalogStick(player, stick, x, y); }, py::arg("x"), py::arg("y"), py::arg("stick") = 0, py::arg("player") = 0, "Experimental. Hold normalized X/Y in [-1, 1] for the left (0) or right (1) stick. "
																																															"Positive X is right and positive Y is down. RetroEnv only accepts the players and sticks "
																																															"enabled by its experimental analog action space. BK2 movies omit stick input.")
		.def("get_state", &PyRetroEmulator::getState)
		.def("set_state", &PyRetroEmulator::setState)
		.def("get_screen", &PyRetroEmulator::getScreen)
		.def("get_rotation", &PyRetroEmulator::getRotation)
		.def("get_screen_rate", &PyRetroEmulator::getScreenRate)
		.def("get_audio", &PyRetroEmulator::getAudio)
		.def("get_audio_rate", &PyRetroEmulator::getAudioRate)
		.def("get_resolution", &PyRetroEmulator::getResolution)
		.def("configure_data", &PyRetroEmulator::configureData)
		.def("add_cheat", &PyRetroEmulator::addCheat)
		.def("clear_cheats", &PyRetroEmulator::clearCheats)
		.def_static("load_core_info", &PyRetroEmulator::loadCoreInfo);

	py::class_<PyMemoryView>(m, "Memory")
		.def(py::init<Retro::AddressSpace&>())
		.def("extract", &PyMemoryView::extract, py::arg("address"), py::arg("type"))
		.def("assign", &PyMemoryView::assign, py::arg("address"), py::arg("type"), py::arg("value"))
		.def_property_readonly("blocks", &PyMemoryView::blocks)
		.def("__setitem__", &PyMemoryView::setitem, py::arg("item"), py::arg("value"))
		.def("__getitem__", &PyMemoryView::getitem, py::arg("item"));

	py::class_<PySearch>(m, "Search")
		.def(py::init<py::handle>(), py::arg("types") = py::none())
		.def("num_results", &PySearch::numResults)
		.def("has_unique_result", &PySearch::hasUniqueResult)
		.def("unique_result", &PySearch::uniqueResult)
		.def("result_at", &PySearch::resultAt, py::arg("index"), "Return one ((address, mult, div, bias), type) row without expanding the search.")
		.def("typed_results", &PySearch::typedResults);

	py::class_<PyGameData, std::shared_ptr<PyGameData>>(m, "GameDataGlue")
		.def(py::init<>())
		.def("load", &PyGameData::load, py::arg("data") = py::none(), py::arg("scen") = py::none())
		.def("save", &PyGameData::save, py::arg("data") = py::none(), py::arg("scen") = py::none())
		.def("reset", &PyGameData::reset)
		.def("filter_action", &PyGameData::filterAction)
		.def("valid_actions", &PyGameData::validActions)
		.def("update_ram", &PyGameData::updateRam, py::arg("update_scenario") = true)
		.def("lookup_value", &PyGameData::lookupValue)
		.def("set_value", &PyGameData::setValue)
		.def("lookup_all", &PyGameData::lookupAll)
		.def("get_variable", &PyGameData::getVariable)
		.def("set_variable", &PyGameData::setVariable)
		.def("remove_variable", &PyGameData::removeVariable)
		.def("list_variables", &PyGameData::listVariables)
		.def("search", &PyGameData::search)
		.def("delta_search", &PyGameData::deltaSearch)
		.def("get_search", &PyGameData::getSearch)
		.def("remove_search", &PyGameData::removeSearch)
		.def("list_searches", &PyGameData::listSearches)
		.def("current_reward", &PyGameData::currentReward, py::arg("player") = 0)
		.def("total_reward", &PyGameData::totalReward, py::arg("player") = 0)
		.def("is_done", &PyGameData::isDone)
		.def("crop_info", &PyGameData::cropInfo, py::arg("player") = 0)
		.def_property_readonly("memory", &PyGameData::memory);

	py::class_<PyMovie>(m, "Movie")
		.def(py::init<py::str, bool, unsigned>(), py::arg("path"), py::arg("record") = false, py::arg("players") = 1)
		.def("configure", &PyMovie::configure)
		.def("get_game", &PyMovie::getGameName)
		.def("step", &PyMovie::step, py::arg("frame_advance") = false)
		.def_property_readonly("starts_with_reset", &PyMovie::startsWithReset,
			"Whether the first input represents the neutral frame within env.reset().")
		.def_property_readonly("is_frame_advance", &PyMovie::isFrameAdvance,
			"Whether the current input frame was recorded with scenario evaluation paused.")
		.def("close", &PyMovie::close)
		.def_property_readonly("players", &PyMovie::players)
		.def("get_key", &PyMovie::getKey)
		.def("set_key", &PyMovie::setKey)
		.def("get_state", &PyMovie::getState)
		.def("set_state", &PyMovie::setState, py::arg("data"), py::arg("starts_with_reset") = false);

	m.def("core_path", &::corePath, py::arg("hint") = py::none());
	m.def("data_path", &::dataPath, py::arg("hint") = py::none());
	m.def("_scenario_reward_order", [](const std::vector<string>& names) {
		// Scenario loads JSON object keys in sorted order, then evaluates the native map.
		Scenario::RewardVariables variables;
		for (const auto& name : names) {
			variables.emplace(name, Scenario::RewardSpec{});
		}
		std::vector<string> order;
		for (const auto& variable : variables) {
			order.push_back(variable.first);
		}
		return order;
	});
}
