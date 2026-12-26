#include "movie-bk2.h"

#include <cstdio>
#include <cstring>
#include <exception>
#include <sstream>
#include <stdexcept>

#include "coreinfo.h"

using namespace std;
using namespace Retro;

// One byte per input frame (1 pauses the scenario). Keep the standard BK2
// input log unchanged so other readers can still replay the controller inputs.
static const char* const s_frameAdvancePath = "StableRetro/FrameAdvance.bin";

static const unordered_map<string, char> s_keyNames{
	make_pair("A", 'A'),
	make_pair("B", 'B'),
	make_pair("C", 'C'),
	make_pair("X", 'X'),
	make_pair("Y", 'Y'),
	make_pair("Z", 'Z'),
	make_pair("START", 'S'),
	make_pair("SELECT", 's'),
	make_pair("MODE", 'M'),
	make_pair("UP", 'U'),
	make_pair("DOWN", 'D'),
	make_pair("LEFT", 'L'),
	make_pair("RIGHT", 'R'),
	make_pair("L", 'l'),
	make_pair("R", 'r'),
	make_pair("BUTTON", 'B'),
};

static const unordered_map<char, string> s_buttonNames{
	make_pair('A', "A"),
	make_pair('B', "B"),
	make_pair('C', "C"),
	make_pair('X', "X"),
	make_pair('Y', "Y"),
	make_pair('Z', "Z"),
	make_pair('S', "Start"),
	make_pair('s', "Select"),
	make_pair('M', "Mode"),
	make_pair('U', "Up"),
	make_pair('D', "Down"),
	make_pair('L', "Left"),
	make_pair('R', "Right"),
	make_pair('l', "L"),
	make_pair('r', "R"),
};

static const unordered_map<string, unordered_map<char, string>> s_platformButtonNames{
	make_pair<string, unordered_map<char, string>>("Atari2600", {
																	make_pair('B', "Button"),
																}),
};

unique_ptr<Movie> MovieBK2::load(const string& path) {
	unique_ptr<Zip> zip = make_unique<Zip>(path);
	if (!zip->open()) {
		return nullptr;
	}
	if (!zip->openFile("Input Log.txt")) {
		return nullptr;
	}
	if (!zip->openFile("Header.txt")) {
		return nullptr;
	}
	if (!zip->openFile("Core.bin")) {
		return nullptr;
	}
	return make_unique<MovieBK2>(move(zip));
}

MovieBK2::MovieBK2(unique_ptr<Zip> zip)
	: m_zip(move(zip))
	, m_log(m_zip->openFile("Input Log.txt"))
	, m_frameAdvanceLog(openFrameAdvanceLog(false)) {
	string platform;

	Zip::File* header = m_zip->openFile("Header.txt");
	while (true) {
		string headerLine = header->readline();
		if (headerLine.empty()) {
			break;
		}
		if (headerLine.compare(0, 8, "Platform") == 0) {
			platform = headerLine.substr(9);
			if (platform == "GEN") {
				platform = "Genesis";
			} else if (platform == "SNES") {
				platform = "Snes";
			} else if (platform == "NES") {
				platform = "Nes";
			} else if (platform == "A26") {
				platform = "Atari2600";
			}
			loadKeymap(platform);
		}
		if (headerLine.compare(0, 8, "GameName") == 0) {
			m_gameName = headerLine.substr(9);
		}
		if (headerLine.compare(0, 17, "StableRetroStart ") == 0) {
			if (headerLine != "StableRetroStart Reset" && headerLine != "StableRetroStart Snapshot") {
				throw invalid_argument("Invalid StableRetroStart in movie header");
			}
			m_startsWithReset = headerLine == "StableRetroStart Reset";
		}
	}

	string tmp = m_log->readline();
	if (tmp == "[Input]") {
		tmp = m_log->readline();
		size_t pos = 0;
		while ((pos = tmp.find('|')) != std::string::npos) {
			string field = tmp.substr(0, pos);
			size_t start = field.find_first_not_of('#');
			if (start != string::npos && field[start] == 'P' && field.compare(start, 5, "Power") != 0) {
				size_t used = 0;
				unsigned long player = stoul(field.substr(start + 1), &used);
				if (player < 1 || player > MAX_PLAYERS || start + 1 + used >= field.size()
				    || field[start + 1 + used] != ' ') {
					throw std::invalid_argument("invalid movie player declaration");
				}
				if (player > m_players) {
					m_players = player;
				}
			}
			tmp.erase(0, pos + 1);
		}
	}

	loadState();
}

MovieBK2::MovieBK2(const std::string& path, bool write, unsigned players)
	: m_zip(make_unique<Zip>(path))
	, m_write(write) {
	if (players < 1 || players > MAX_PLAYERS) {
		throw std::invalid_argument("movie players must be in 1..4");
	}
	m_players = players;
	if (!m_zip->open(write)) {
		throw runtime_error("Could not open BK2 movie: " + path);
	}
	m_log = m_zip->openFile("Input Log.txt", write);
	m_frameAdvanceLog = openFrameAdvanceLog(write);
	if (write) {
		m_startsWithReset = false;
		stringstream headerText;
		headerText << "[Input]" << '\n';
		m_log->write(static_cast<const void*>(headerText.str().c_str()), headerText.str().size());
	} else {
		loadState();
	}
}

MovieBK2::~MovieBK2() {
	try {
		close();
	} catch (const std::exception& error) {
		// Explicit close() can propagate errors, but cleanup must not throw.
		std::fprintf(stderr, "Failed to finalize BK2 movie: %s\n", error.what());
	}
}

Zip::File* MovieBK2::openFrameAdvanceLog(bool write) {
	auto* log = m_zip->openFile(s_frameAdvancePath, write);
	if (!log && (write || m_zip->hasFile(s_frameAdvancePath))) {
		throw runtime_error("Cannot open StableRetro/FrameAdvance.bin");
	}
	return log;
}

string MovieBK2::getGameName() const {
	return m_gameName;
}

void MovieBK2::loadKeymap(const string& platform) {
	vector<string> buttons = Retro::buttons(platform);
	for (int i = 0; i < buttons.size(); ++i) {
		const auto& button = s_keyNames.find(buttons[i]);
		if (button != s_keyNames.end()) {
			m_keymap[button->second] = i;
			m_buttonmap[i] = button->second;
		}
	}
	if (m_write) {
		string realPlatform = platform;
		if (platform == "Genesis") {
			realPlatform = "GEN";
		} else if (platform == "Snes") {
			realPlatform = "SNES";
		} else if (platform == "Nes") {
			realPlatform = "NES";
		} else if (platform == "Atari2600") {
			realPlatform = "A26";
		}
		m_coreName = platform;
		m_platform = realPlatform;
	}
}

void MovieBK2::setGameName(const std::string& name) {
	m_gameName = name;
}

void MovieBK2::setStartsWithReset(bool reset) {
	if (!m_headerWritten) {
		m_startsWithReset = reset;
	}
}

void MovieBK2::writeHeader() {
	if (m_headerWritten) {
		return;
	}
	Zip::File* header = m_zip->openFile("Header.txt", true);
	stringstream headerText;
	headerText << "MovieVersion Retro" << '\n';
	headerText << "Author ?" << '\n';
	headerText << "emuVersion ?" << '\n';
	headerText << "Platform " << m_platform << '\n';
	headerText << "GameName " << m_gameName << '\n';
	headerText << "SHA1 ?" << '\n';
	headerText << "Core ?" << '\n';
	headerText << "rerecordCount 1" << '\n';
	headerText << "StableRetroStart " << (m_startsWithReset ? "Reset" : "Snapshot") << '\n';
	header->write(static_cast<const void*>(headerText.str().c_str()), headerText.str().size());

	headerText.str("LogKey:#Reset|Power|#");
	for (unsigned p = 1; p < m_players + 1; ++p) {
		for (const auto& key : m_buttonmap) {
			if (s_platformButtonNames.find(m_coreName) != s_platformButtonNames.end()) {
				const auto& platformButtons = s_platformButtonNames.at(m_coreName);
				if (platformButtons.find(key.second) != platformButtons.end()) {
					headerText << "P" << p << " " << platformButtons.at(key.second) << "|";
					continue;
				}
			}
			headerText << "P" << p << " " << s_buttonNames.at(key.second) << "|";
		}
	}
	headerText << '\n';
	m_headerWritten = true;
	m_log->write(static_cast<const void*>(headerText.str().c_str()), headerText.str().size());
}

bool MovieBK2::step() {
	if (!m_log) {
		return false;
	}
	if (m_write) {
		if (!m_headerWritten) {
			writeHeader();
		}
		stringstream line;
		line << "|..|";
		for (unsigned i = 0; i < m_players; ++i) {
			for (const auto& key : m_buttonmap) {
				if (m_keys[i] & (1 << key.first)) {
					line << key.second;
				} else {
					line << '.';
				}
			}
			m_keys[i] = 0;
			line << '|';
		}
		line << '\n';
		m_log->write(static_cast<const void*>(line.str().c_str()), line.str().size());
		const uint8_t advance = m_frameAdvance;
		m_frameAdvanceLog->write(&advance, sizeof(advance));
		return true;
	} else {
		m_frameAdvance = false;
		string tmp = m_log->readline();
		while (tmp.size() && tmp[0] != '|') {
			tmp = m_log->readline();
		}
		if (!tmp.size()) {
			uint8_t extra;
			if (m_frameAdvanceLog && m_frameAdvanceLog->read(&extra, 1) != 0) {
				throw runtime_error("Invalid FrameAdvance.bin length or read error at end of movie");
			}
			return false;
		}
		auto iter = tmp.begin();
		if (*iter == '|') {
			++iter;
			while (iter != tmp.end() && *iter != '|') {
				// Ignore commands
				++iter;
			}
			if (iter == tmp.end()) {
				return false;
			}
			for (unsigned i = 0; i < m_players; ++i) {
				if (iter == tmp.end()) {
					return false;
				}
				m_keys[i] = 0;
				++iter;
				while (iter != tmp.end() && *iter != '|') {
					if (*iter == '.') {
						++iter;
						continue;
					}
					auto found = m_keymap.find(*iter);
					if (found != m_keymap.end()) {
						m_keys[i] |= 1 << found->second;
					}
					++iter;
				}
			}
			if (m_frameAdvanceLog) {
				uint8_t advance;
				if (m_frameAdvanceLog->read(&advance, 1) != 1) {
					throw runtime_error("Truncated or unreadable FrameAdvance.bin");
				}
				if (advance > 1) {
					throw runtime_error("Invalid frame advance marker in FrameAdvance.bin");
				}
				m_frameAdvance = advance == 1;
			}
			return true;
		}
	}
	return false;
}

void MovieBK2::close() {
	if (!m_zip) {
		return;
	}
	if (m_write) {
		const char* footerText = "[/Input]";
		m_log->write(static_cast<const void*>(footerText), strlen(footerText));
		if (!m_state.empty()) {
			auto state = m_zip->openFile("Core.bin", true);
			state->write(m_state.data(), m_state.size());
		}
	}
	m_zip->close();
	m_zip.reset();
}

bool MovieBK2::getState(vector<uint8_t>* state) const {
	if (m_state.empty()) {
		return false;
	}
	state->resize(m_state.size());
	memcpy(state->data(), m_state.data(), m_state.size());
	return true;
}

void MovieBK2::setState(const uint8_t* state, size_t size) {
	m_state.resize(size);
	memcpy(m_state.data(), state, size);
}

void MovieBK2::loadState() {
	Zip::File* state = m_zip->openFile("Core.bin");
	if (!state) {
		m_state.clear();
		return;
	}
	m_state.clear();
	m_state.resize(2048);
	ssize_t read;
	while ((read = state->read(&*(m_state.end() - 2048), 2048)) == 2048) {
		m_state.resize(m_state.size() + 2048);
	}
	m_state.resize(m_state.size() - 2048 + read);
}
