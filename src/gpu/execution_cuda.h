#pragma once

#include <cuda_runtime.h>

#include <stdexcept>

namespace Retro {
namespace Gpu {

inline unsigned executionWidth(unsigned count, int device) {
	cudaDeviceProp properties{};
	const cudaError_t error = cudaGetDeviceProperties(&properties, device);
	if (error != cudaSuccess)
		throw std::runtime_error(cudaGetErrorString(error));
	// Small blocks expose independent instruction streams in divergent CPU interpreters.
	unsigned width = 1;
	while (width < 32 && (count + width - 1) / width > unsigned(properties.multiProcessorCount) * 16)
		width *= 2;
	return width;
}

}
}
