#pragma once
#include <cuda_runtime.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

namespace Retro {
namespace Gpu {
inline void check(cudaError_t error) {
	if (error != cudaSuccess)
		throw std::runtime_error(cudaGetErrorString(error));
}

inline int currentDevice() {
	int index;
	check(cudaGetDevice(&index));
	return index;
}

class DeviceStorage {
	std::vector<void*> allocations;

public:
	const int device = currentDevice();
	DeviceStorage() = default;
	DeviceStorage(const DeviceStorage&) = delete;
	DeviceStorage& operator=(const DeviceStorage&) = delete;

	~DeviceStorage() {
		int previous = device;
		cudaGetDevice(&previous);
		cudaSetDevice(device);
		for (void* pointer : allocations)
			cudaFree(pointer);
		cudaSetDevice(previous);
	}

	template<class T>
	T* allocate(size_t count) {
		allocations.push_back(nullptr);
		check(cudaMalloc(&allocations.back(), count * sizeof(T)));
		return static_cast<T*>(allocations.back());
	}
};

inline const uint16_t* deviceActionMasks(pybind11::object input, unsigned count, int device) {
	const pybind11::dict a = input.attr("__cuda_array_interface__").cast<pybind11::dict>();
	if (a["shape"].cast<std::vector<unsigned>>() != std::vector<unsigned>{ count } ||
		a["typestr"].cast<std::string>() != "<u2" ||
		(a.contains("strides") && !a["strides"].is_none() &&
			a["strides"].cast<std::vector<int>>() != std::vector<int>{ 2 }))
		throw pybind11::value_error("Expected contiguous uint16 masks");
	auto addr = a["data"].cast<pybind11::tuple>()[0].cast<uintptr_t>();
	if (!addr || addr % 2)
		throw pybind11::value_error("Invalid CUDA action pointer");
	const auto* p = reinterpret_cast<const uint16_t*>(addr);
	cudaPointerAttributes info{};
	check(cudaPointerGetAttributes(&info, p));
	if ((info.type != cudaMemoryTypeDevice && info.type != cudaMemoryTypeManaged) ||
		info.device != device)
		throw pybind11::value_error("CUDA actions must belong to the batch device");
	if (!a.contains("stream") || a["stream"].is_none())
		check(cudaDeviceSynchronize());
	else {
		const auto stream = a["stream"].cast<uintptr_t>();
		if (!stream)
			throw pybind11::value_error("Invalid CUDA producer stream");
		if (stream != 1)
			check(cudaStreamSynchronize(reinterpret_cast<cudaStream_t>(stream)));
	}
	return p;
}
}
}
