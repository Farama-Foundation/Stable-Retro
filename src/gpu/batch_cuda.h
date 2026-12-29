#pragma once
#include <cuda_runtime.h>
#include <pybind11/pybind11.h>
#include <pybind11/numpy.h>
#include <algorithm>
#include <pybind11/stl.h>

#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

namespace Retro {
namespace Gpu {
// Python checks this contract before allocating a batch. Bump the version for
// incompatible changes and add feature bits for independently required APIs.
enum GpuFeature : unsigned { RepeatCheckpoint = 1u << 0, AudioMixToggle = 1u << 1, NativeGambatteHost = 1u << 2 };

inline void bindGpuAbi(pybind11::module_& module, unsigned features = 0) {
	module.attr("gpu_abi_version") = 1;
	module.attr("gpu_features") = features;
}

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
	void allocateBytes(T*& pointer, size_t bytes) {
		allocations.push_back(nullptr);
		check(cudaMalloc(&allocations.back(), bytes));
		pointer = static_cast<T*>(allocations.back());
	}

	template<class T>
	T* allocate(size_t count) {
		T* pointer;
		allocateBytes(pointer, count * sizeof(T));
		return pointer;
	}
};

inline pybind11::object deviceView(pybind11::object owner, const void* p, pybind11::tuple shape) {
	return pybind11::module_::import("stable_retro.gpu.reference").attr("DeviceArray")(
		std::move(owner), reinterpret_cast<uintptr_t>(p), shape, "|u1");
}

inline void waitForProducer(const pybind11::dict& interface) {
	if (!interface.contains("stream") || interface["stream"].is_none())
		check(cudaDeviceSynchronize());
	else {
		const auto stream = interface["stream"].cast<uintptr_t>();
		if (!stream)
			throw pybind11::value_error("Invalid CUDA producer stream");
		if (stream != 1)
			check(cudaStreamSynchronize(reinterpret_cast<cudaStream_t>(stream)));
	}
}

using LaneIndices = pybind11::array_t<int64_t, pybind11::array::c_style>;
inline LaneIndices laneIndices(const pybind11::object& selected, int count) {
	if (!LaneIndices::check_(selected))
		throw pybind11::value_error("Expected a contiguous array of int64 lane indices");
	const auto indices = selected.cast<LaneIndices>();
	if (indices.ndim() != 1 || indices.size() > count)
		throw pybind11::value_error("Invalid lane selection size");
	for (pybind11::ssize_t i = 0; i < indices.size(); ++i)
		if (indices.data()[i] < 0 || indices.data()[i] >= count)
			throw pybind11::value_error("Lane index out of range");
	return indices;
}

inline void validateResetMask(const pybind11::array_t<uint8_t, pybind11::array::c_style>& mask, unsigned count) {
	if (mask.ndim() != 1 || mask.size() != count ||
		std::any_of(mask.data(), mask.data() + count, [](uint8_t value) { return value > 1; }))
		throw pybind11::value_error("Expected one uint8 boolean reset mask per instance");
}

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
	waitForProducer(a);
	return p;
}
}
}
