// Qualified Stella cartridge hardware shared by the host and CUDA loaders.
#pragma once

#include "machine.h"
#include <cstddef>
#include <stdexcept>
#include <string>

namespace Atari2600 {
struct Cartridge {
	const char* romSha1;
	const char* startSha256;
	const char* stateTag;
	unsigned size;
	Controller controller;
};
#include "profile.inc"

inline const Cartridge& qualifiedCartridge(std::size_t size, const std::string& romHash, const std::string& stateHash) {
	for (const auto& cartridge : cartridges)
		if (size == cartridge.size && romHash == cartridge.romSha1 && stateHash == cartridge.startSha256)
			return cartridge;
	throw std::invalid_argument("Expected a qualified Atari ROM and matching Start state");
}
}
