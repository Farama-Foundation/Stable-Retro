#!/usr/bin/env bash

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

case "${1:-}" in
	format)
		# libretro.h is the upstream API header, even though it lives in src/.
		git ls-files -z -- 'src/*.cpp' 'src/*.h' 'tests/*.cpp' 'tests/*.h' ':!src/libretro.h' |
			xargs -0 clang-format --dry-run --Werror
		;;
	tidy)
		# Enable the optional Linux renderer and Qt editor. Generate their UI
		# headers without building the emulator cores linked by the editor.
		cmake -S . -B build/lint -DCMAKE_BUILD_TYPE=Release \
			-DCMAKE_EXPORT_COMPILE_COMMANDS=ON -DCMAKE_AUTOGEN_ORIGIN_DEPENDS=OFF \
			-DBUILD_UI=ON -DENABLE_HW_RENDER=ON
		cmake --build build/lint --target gym-retro-integration_autogen
		# The NES and Atari host tests use generated headers even on a lint
		# runner with no CUDA toolkit.
		stella_headers=build/lint/stella-generated
		python3 cores/gpu/nes/generate_machine.py
		python3 cores/gpu/atari2600/generate_machine.py "$stella_headers"
		clang-tidy --verify-config
		# CMake unconditionally disables the Cap'n Proto serialization target.
		git ls-files -z -- 'src/*.cpp' 'tests/*.cpp' ':!src/data-capnp.cpp' |
			xargs -0 -n 1 -P 2 clang-tidy --quiet -p build/lint \
				--extra-arg="-I$PWD/cores/gpu/atari2600" \
				--extra-arg=-isystem --extra-arg="$PWD/$stella_headers"
		;;
	*)
		echo "Usage: $0 {format|tidy}" >&2
		exit 2
		;;
esac
