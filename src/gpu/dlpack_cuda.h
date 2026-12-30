#pragma once

#include "batch_cuda.h"
#include <memory>

namespace Retro {
namespace Gpu {
namespace py = pybind11;
// The stable DLPack C ABI; exported tensors retain the Python batch owner.
namespace dlpack {
struct Device {
	std::int32_t type, id;
};
struct DataType {
	std::uint8_t code, bits;
	std::uint16_t lanes;
};
struct Tensor {
	void* data;
	Device device;
	std::int32_t ndim;
	DataType dtype;
	std::int64_t* shape;
	std::int64_t* strides;
	std::uint64_t byte_offset;
};
struct Managed {
	Tensor tensor;
	void* context;
	void (*deleter)(Managed*);
};
struct Owner {
	Managed managed;
	py::object batch;
	std::vector<std::int64_t> shape, strides;
};
}

inline int viewDevice(uintptr_t address) {
	cudaPointerAttributes attrs{};
	check(cudaPointerGetAttributes(&attrs, reinterpret_cast<void*>(address)));
	if (attrs.type != cudaMemoryTypeDevice && attrs.type != cudaMemoryTypeManaged)
		throw py::value_error("Expected CUDA device storage");
	return attrs.device;
}

// All batch operations are synchronous. Finish outstanding writes before handing
// a view to a DLPack consumer on any stream, including legacy producers.
inline py::capsule exportDlpack(py::object view) {
	const auto a = view.attr("__cuda_array_interface__").cast<py::dict>();
	const auto addr = a["data"].cast<py::tuple>()[0].cast<uintptr_t>();
	const int device = viewDevice(addr);
	if (currentDevice() != device)
		throw py::value_error("CUDA device mismatch");
	check(cudaDeviceSynchronize());
	const auto dtype = py::dtype::from_args(a["typestr"]);
	if (!dtype.attr("isnative").cast<bool>())
		throw py::value_error("DLPack requires native byte order");
	const int itemsize = dtype.attr("itemsize").cast<int>();
	unsigned code;
	switch (dtype.kind()) {
	case 'i':
		code = 0;
		break;
	case 'u':
		code = 1;
		break;
	case 'f':
		code = 2;
		break;
	case 'b':
		code = 6;
		break;
	default:
		throw py::value_error("Unsupported CUDA view dtype");
	}
	auto value = std::unique_ptr<dlpack::Owner>(new dlpack::Owner{});
	value->batch = std::move(view);
	value->shape = a["shape"].cast<std::vector<int64_t>>();
	if (!a["strides"].is_none()) {
		value->strides = a["strides"].cast<std::vector<int64_t>>();
		if (value->strides.size() != value->shape.size())
			throw py::value_error("Invalid CUDA view strides");
		for (auto& stride : value->strides) {
			if (stride % itemsize)
				throw py::value_error("Invalid DLPack element stride");
			stride /= itemsize;
		}
	}
	value->managed.tensor = { reinterpret_cast<void*>(addr), { 2, device }, int32_t(value->shape.size()),
		{ uint8_t(code), uint8_t(itemsize * 8), 1 }, value->shape.data(),
		value->strides.empty() ? nullptr : value->strides.data(), 0 };
	value->managed.context = value.get();
	value->managed.deleter = [](dlpack::Managed* managed) {
		py::gil_scoped_acquire gil;
		delete static_cast<dlpack::Owner*>(managed->context);
	};
	py::capsule result(&value->managed, "dltensor", [](PyObject* capsule) {
		if (PyCapsule_IsValid(capsule, "dltensor")) {
			auto* managed = static_cast<dlpack::Managed*>(PyCapsule_GetPointer(capsule, "dltensor"));
			managed->deleter(managed);
		}
	});
	value.release();
	return result;
}
}
}
