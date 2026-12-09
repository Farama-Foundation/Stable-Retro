#include "scenario.h"
#include "image_cuda.h"
#include "dlpack_cuda.h"

#include <cuda_runtime.h>
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <cmath>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

namespace py = pybind11;

namespace {

void check(cudaError_t error) {
	if (error != cudaSuccess) {
		throw std::runtime_error(cudaGetErrorString(error));
	}
}

using Retro::Gpu::waitForProducer;

template<typename T>
struct Buffer {
	T* data = nullptr;
	Buffer() = default;
	Buffer(const Buffer&) = delete;
	Buffer& operator=(const Buffer&) = delete;
	~Buffer() { cudaFree(data); }
	void allocate(size_t count) {
		if (count) {
			check(cudaMalloc(reinterpret_cast<void**>(&data), count * sizeof(T)));
			check(cudaMemset(data, 0, count * sizeof(T)));
		}
	}
	void upload(const T* source, size_t count) {
		allocate(count);
		if (count) {
			check(cudaMemcpy(data, source, count * sizeof(T), cudaMemcpyHostToDevice));
		}
	}
};

using Integers = py::array_t<int64_t, py::array::c_style | py::array::forcecast>;
using Floats = py::array_t<float, py::array::c_style | py::array::forcecast>;
using Bytes = py::array_t<uint8_t, py::array::c_style>;
using Words = py::array_t<uint16_t, py::array::c_style | py::array::forcecast>;

__global__ void lookupActionsKernel(const void* input, bool wide, int count,
	const uint16_t* table, int tableSize, uint16_t* output, unsigned* error) {
	const int env = blockIdx.x * blockDim.x + threadIdx.x;
	if (env >= count) {
		return;
	}
	const int64_t value = wide ? static_cast<const int64_t*>(input)[env] : static_cast<const uint16_t*>(input)[env];
	if (value < 0 || value >= tableSize) {
		atomicOr(error, 1u);
		return;
	}
	output[env] = table[value];
}

class ActionEncoder {
public:
	ActionEncoder(int count, Words table)
		: count_(count) {
		if (count < 1 || count > 65536 || table.ndim() != 1 || table.size() < 1 || table.size() > 65536) {
			throw std::invalid_argument("Invalid action batch/table size");
		}
		check(cudaGetDevice(&device_));
		tableSize_ = static_cast<int>(table.size());
		table_.upload(table.data(), table.size());
		output_.allocate(count);
		error_.allocate(1);
	}

	uintptr_t encode(const py::object& actions) {
		int device;
		check(cudaGetDevice(&device));
		if (device != device_) {
			throw std::runtime_error("The CUDA device changed during this batch's lifetime");
		}
		const auto interface = actions.attr("__cuda_array_interface__").cast<py::dict>();
		const auto shape = interface["shape"].cast<std::vector<py::ssize_t>>();
		const auto type = interface["typestr"].cast<std::string>();
		const bool wide = type == "<i8";
		if (shape != std::vector<py::ssize_t>{ count_ } || (!wide && type != "<u2")) {
			throw std::invalid_argument("Device actions must be CUDA uint16 or int64 Stable Retro masks");
		}
		if (interface.contains("strides") && !interface["strides"].is_none() &&
			interface["strides"].cast<std::vector<py::ssize_t>>() != std::vector<py::ssize_t>{ wide ? 8 : 2 }) {
			throw std::invalid_argument("Device action masks must be contiguous");
		}
		const auto pointer = interface["data"].cast<py::tuple>()[0].cast<uintptr_t>();
		if (!pointer) {
			throw std::invalid_argument("Null CUDA action pointer");
		}
		if (pointer % (wide ? alignof(int64_t) : alignof(uint16_t))) {
			throw std::invalid_argument("CUDA action pointer must be aligned to its dtype");
		}
		cudaPointerAttributes attributes{};
		check(cudaPointerGetAttributes(&attributes, reinterpret_cast<const void*>(pointer)));
		if (attributes.device != device_ ||
			(attributes.type != cudaMemoryTypeDevice && attributes.type != cudaMemoryTypeManaged)) {
			throw std::invalid_argument("Action masks must belong to the batch's CUDA device");
		}
		waitForProducer(interface);
		check(cudaMemset(error_.data, 0, sizeof(unsigned)));
		lookupActionsKernel<<<(count_ + 127) / 128, 128>>>(
			reinterpret_cast<const void*>(pointer), wide, count_, table_.data, tableSize_, output_.data, error_.data);
		check(cudaGetLastError());
		unsigned error;
		check(cudaMemcpy(&error, error_.data, sizeof(error), cudaMemcpyDeviceToHost));
		if (error) {
			throw std::invalid_argument("Device action masks contain unsupported button bits");
		}
		return reinterpret_cast<uintptr_t>(output_.data);
	}

private:
	int count_, tableSize_, device_;
	Buffer<uint16_t> table_, output_;
	Buffer<unsigned> error_;
};

__global__ void evaluateKernel(Retro::Gpu::ScenarioProgram program, const uint8_t* ram,
	int count, int stride, const uint8_t* resetMask,
	int64_t* values, int64_t* previous, float* rewards, uint8_t* dones) {
	const int env = blockIdx.x * blockDim.x + threadIdx.x;
	if (env >= count || (resetMask && !resetMask[env])) {
		return;
	}
	int64_t* current = values + static_cast<size_t>(env) * program.variableCount;
	int64_t* last = previous + static_cast<size_t>(env) * program.variableCount;
	for (int i = 0; i < program.variableCount; ++i) {
		current[i] = Retro::Gpu::readVariable(ram + static_cast<size_t>(env) * stride, program.variables + i * 4);
	}
	if (rewards) {
		rewards[env] = resetMask ? 0 : Retro::Gpu::reward(program, current, last);
		dones[env] = resetMask ? 0 : Retro::Gpu::done(program, current, last);
	}
	for (int i = 0; i < program.variableCount; ++i) {
		last[i] = current[i];
	}
}

__global__ void encodeActionsKernel(const void* input, bool wide, bool filtered, int count,
	uint8_t* output, unsigned* error) {
	const int env = blockIdx.x * blockDim.x + threadIdx.x;
	if (env >= count) {
		return;
	}
	const int64_t value = wide ? static_cast<const int64_t*>(input)[env] : static_cast<const uint16_t*>(input)[env];
	if (value < 0 || value > 0x1FF) {
		atomicOr(error, 1u);
		return;
	}
	unsigned mask = static_cast<unsigned>(value);
	if (filtered) {
		mask &= 0x1F1;
		if ((mask & 0x30) == 0x30)
			mask &= ~0x30;
		if ((mask & 0xC0) == 0xC0)
			mask &= ~0xC0;
	}
	output[env] = static_cast<uint8_t>((mask & 0xFC) | ((mask & 1) << 1) | ((mask >> 8) & 1));
}

__global__ void gatherValues(const int64_t* values, int width, const int64_t* indices, int64_t* selected) {
	const int row = blockIdx.x;
	const int column = threadIdx.x;
	if (column < width)
		selected[size_t(row) * width + column] = values[indices[row] * width + column];
}

template<typename T>
py::array_t<T> download(const T* pointer, const std::vector<py::ssize_t>& shape) {
	py::array_t<T> array(shape);
	check(cudaMemcpy(array.mutable_data(), pointer, static_cast<size_t>(array.size()) * sizeof(T), cudaMemcpyDeviceToHost));
	return array;
}

class ScenarioBatch {
public:
	ScenarioBatch(int count, int stride, Integers variables, Integers rewards, Floats weights, Integers done)
		: count_(count)
		, stride_(stride) {
		if (count < 1 || count > 65536 || stride < 1 || stride > 65536) {
			throw std::invalid_argument("Invalid scenario batch/RAM size");
		}
		check(cudaGetDevice(&device_));
		validateShape(variables, 4, 1, 64);
		validateShape(rewards, 4, 0, 64);
		validateShape(weights, 2, rewards.shape(0), rewards.shape(0));
		validateShape(done, 6, 1, 128);
		const int variableCount = static_cast<int>(variables.shape(0));
		for (py::ssize_t i = 0; i < variables.shape(0); ++i) {
			const int64_t* spec = variables.data(i);
			if (spec[0] < 0 || spec[0] > stride || spec[1] < 1 || spec[1] > 8 ||
				spec[0] + spec[1] > stride || spec[2] < 0 || spec[2] > 1 ||
				spec[3] < 0 || spec[3] > 3 || (spec[3] < 2 && spec[1] > 4)) {
				throw std::invalid_argument("Invalid RAM variable");
			}
			hasDecimal_ |= spec[3] >= 2;
		}
		for (py::ssize_t i = 0; i < rewards.shape(0); ++i) {
			validateTerm(rewards.data(i), variableCount, true);
			if (!std::isfinite(weights.at(i, 0)) || !std::isfinite(weights.at(i, 1))) {
				throw std::invalid_argument("Nonfinite reward coefficient");
			}
		}
		int stack = 0;
		for (py::ssize_t i = 0; i < done.shape(0); ++i) {
			const int64_t* instruction = done.data(i);
			if (instruction[0] == 0) {
				validateTerm(instruction + 1, variableCount, false);
				++stack;
			} else if ((instruction[0] == 1 || instruction[0] == 2) &&
					   instruction[5] >= 0 && instruction[5] <= stack) {
				stack = stack - static_cast<int>(instruction[5]) + 1;
			} else {
				throw std::invalid_argument("Invalid done expression");
			}
		}
		if (stack != 1) {
			throw std::invalid_argument("Unbalanced done expression");
		}
		variables_.upload(variables.data(), variables.size());
		rewardTerms_.upload(rewards.data(), rewards.size());
		weights_.upload(weights.data(), weights.size());
		doneTerms_.upload(done.data(), done.size());
		program_ = { variables_.data, rewardTerms_.data, weights_.data, doneTerms_.data,
			variableCount, static_cast<int>(rewards.shape(0)), static_cast<int>(done.shape(0)) };
		values_.allocate(static_cast<size_t>(count) * variableCount);
		previous_.allocate(static_cast<size_t>(count) * variableCount);
		// A stock SB3 step needs these two host arrays together on every frame.
		stepResults_.allocate(stepResultBytes());
		rewards_ = reinterpret_cast<float*>(stepResults_.data);
		dones_ = stepResults_.data + count * sizeof(float);
		resetMask_.allocate(count);
		actions_.allocate(count);
		zeroFlags_.allocate(count);
		actionError_.allocate(1);
	}

	void evaluate(const py::object& ram, const py::object& resetMask) {
		evaluateRam(ram, resetMask, rewards_, dones_);
	}

private:
	void evaluateRam(const py::object& ram, const py::object& resetMask, float* rewards, uint8_t* dones) {
		int device;
		check(cudaGetDevice(&device));
		if (device != device_) {
			throw std::runtime_error("The CUDA device changed during this batch's lifetime");
		}
		const auto interface = ram.attr("__cuda_array_interface__").cast<py::dict>();
		const auto shape = interface["shape"].cast<std::vector<py::ssize_t>>();
		const std::string type = interface["typestr"].cast<std::string>();
		if (shape != std::vector<py::ssize_t>{ count_, stride_ } || (type != "|u1" && type != "<u1")) {
			throw std::invalid_argument("Scenario RAM must be contiguous CUDA uint8 (num_envs, ram_size)");
		}
		if (interface.contains("strides") && !interface["strides"].is_none() &&
			interface["strides"].cast<std::vector<py::ssize_t>>() != std::vector<py::ssize_t>{ stride_, 1 }) {
			throw std::invalid_argument("Scenario RAM must be contiguous");
		}
		const auto pointer = interface["data"].cast<py::tuple>()[0].cast<uintptr_t>();
		if (!pointer) {
			throw std::invalid_argument("Null CUDA RAM pointer");
		}
		const uint8_t* mask = nullptr;
		if (!resetMask.is_none()) {
			if (!Bytes::check_(resetMask))
				throw py::value_error("Expected a contiguous uint8 reset mask");
			const auto array = resetMask.cast<Bytes>();
			Retro::Gpu::validateResetMask(array, count_);
			check(cudaMemcpy(resetMask_.data, array.data(), count_, cudaMemcpyHostToDevice));
			mask = resetMask_.data;
		}
		waitForProducer(interface);
		evaluateKernel<<<(count_ + 127) / 128, 128>>>(
			program_, reinterpret_cast<const uint8_t*>(pointer), count_, stride_, mask,
			values_.data, previous_.data, rewards, dones);
		check(cudaGetLastError());
		check(cudaStreamSynchronize(nullptr));
	}

public:
	py::dict downloadStepResults() const {
		py::dict result;
		auto host = download(stepResults_.data, { py::ssize_t(stepResultBytes()) });
		result["rewards"] = py::array_t<float>({count_}, {sizeof(float)},
			reinterpret_cast<const float*>(host.data()), host);
		result["dones"] = py::array_t<uint8_t>({count_}, {sizeof(uint8_t)},
			host.data() + count_ * sizeof(float), host);
		return result;
	}

	py::array_t<int64_t> downloadValues(const py::object& selected) {
		const int width = program_.variableCount;
		if (selected.is_none())
			return download(values_.data, {count_, width});
		const auto lanes = Retro::Gpu::laneIndices(selected, count_);
		const int rows = int(lanes.size());
		if (!rows)
			return py::array_t<int64_t>(std::vector<py::ssize_t>{0, width});
		const auto* indices = lanes.data();
		if (std::adjacent_find(indices, indices + rows, [](int64_t a, int64_t b) {
				return b != a + 1;
			}) == indices + rows)
			return download(values_.data + indices[0] * width, {rows, width});

		// Gather scattered or reordered lanes before a single device-to-host copy.
		if (rows > scratchRows_) {
			const int capacity = std::max(rows, std::min(count_, 2 * scratchRows_));
			Buffer<int64_t> next;
			next.allocate(size_t(capacity) * (width + 1));
			std::swap(next.data, scratch_.data);
			scratchRows_ = capacity;
		}
		check(cudaMemcpy(scratch_.data, indices, rows * sizeof(int64_t), cudaMemcpyHostToDevice));
		auto* output = scratch_.data + scratchRows_;
		gatherValues<<<rows, width>>>(values_.data, width, scratch_.data, output);
		check(cudaGetLastError());
		return download(output, {rows, width});
	}

	py::dict results() {
		const auto step = downloadStepResults();
		py::dict result;
		result["values"] = downloadValues(py::none());
		result["rewards"] = step["rewards"];
		result["dones"] = step["dones"];
		return result;
	}

	py::dict pointers() const {
		py::dict result;
		result["values"] = reinterpret_cast<uintptr_t>(values_.data);
		result["rewards"] = reinterpret_cast<uintptr_t>(rewards_);
		result["dones"] = reinterpret_cast<uintptr_t>(dones_);
		result["actions"] = reinterpret_cast<uintptr_t>(actions_.data);
		result["truncated"] = reinterpret_cast<uintptr_t>(zeroFlags_.data);
		return result;
	}

	void encodeActions(const py::object& actions, bool filtered) {
		int device;
		check(cudaGetDevice(&device));
		if (device != device_) {
			throw std::runtime_error("The CUDA device changed during this batch's lifetime");
		}
		const auto interface = actions.attr("__cuda_array_interface__").cast<py::dict>();
		const auto shape = interface["shape"].cast<std::vector<py::ssize_t>>();
		const auto type = interface["typestr"].cast<std::string>();
		const bool wide = type == "<i8";
		if (shape != std::vector<py::ssize_t>{ count_ } || (!wide && type != "<u2")) {
			throw std::invalid_argument("Device actions must be CUDA uint16 or int64 Stable Retro masks");
		}
		if (interface.contains("strides") && !interface["strides"].is_none() &&
			interface["strides"].cast<std::vector<py::ssize_t>>() != std::vector<py::ssize_t>{ wide ? 8 : 2 }) {
			throw std::invalid_argument("Device action masks must be contiguous");
		}
		const auto pointer = interface["data"].cast<py::tuple>()[0].cast<uintptr_t>();
		if (!pointer) {
			throw std::invalid_argument("Null CUDA action pointer");
		}
		if (pointer % (wide ? alignof(int64_t) : alignof(uint16_t))) {
			throw std::invalid_argument("CUDA action pointer must be aligned to its dtype");
		}
		cudaPointerAttributes attributes{};
		check(cudaPointerGetAttributes(&attributes, reinterpret_cast<const void*>(pointer)));
		if (attributes.device != device_ ||
			(attributes.type != cudaMemoryTypeDevice && attributes.type != cudaMemoryTypeManaged)) {
			throw std::invalid_argument("Action masks must belong to the batch's CUDA device");
		}
		waitForProducer(interface);
		check(cudaMemset(actionError_.data, 0, sizeof(unsigned)));
		encodeActionsKernel<<<(count_ + 127) / 128, 128>>>(
			reinterpret_cast<const void*>(pointer), wide, filtered, count_, actions_.data, actionError_.data);
		check(cudaGetLastError());
		unsigned error;
		check(cudaMemcpy(&error, actionError_.data, sizeof(error), cudaMemcpyDeviceToHost));
		if (error) {
			throw std::invalid_argument("Device action masks contain unsupported button bits");
		}
	}

	py::dict captureState() const {
		py::dict result;
		for (const auto& field : stateFields()) {
			std::string bytes(field.size, '\0');
			check(cudaMemcpy(&bytes[0], field.pointer, field.size, cudaMemcpyDeviceToHost));
			result[field.name] = py::bytes(bytes);
		}
		return result;
	}

	void validateState(const py::dict& state) const {
		const auto fields = stateFields();
		if (state.size() != fields.size()) {
			throw std::invalid_argument("Invalid scenario snapshot fields");
		}
		for (const auto& field : fields) {
			if (!state.contains(field.name) || !py::isinstance<py::bytes>(state[field.name]) ||
				py::len(state[field.name]) != field.size) {
				throw std::invalid_argument("Invalid scenario snapshot size/type");
			}
		}
	}

	void restoreState(const py::dict& state, const py::object& ram) {
		validateState(state);
		// Older snapshots can cache decimal values decoded from non-BCD nibbles.
		// Rebuild the delta baseline from machine RAM and keep the saved step result.
		const bool decodeValues = hasDecimal_ && !ram.is_none();
		if (decodeValues) {
			evaluateRam(ram, py::none(), nullptr, nullptr);
		}
		for (const auto& field : stateFields()) {
			if (decodeValues && (field.pointer == values_.data || field.pointer == previous_.data)) {
				continue;
			}
			const auto bytes = state[field.name].cast<std::string>();
			check(cudaMemcpy(field.pointer, bytes.data(), field.size, cudaMemcpyHostToDevice));
		}
	}

private:
	size_t stepResultBytes() const { return size_t(count_) * (sizeof(float) + sizeof(uint8_t)); }

	struct StateField {
		const char* name;
		void* pointer;
		size_t size;
	};

	std::vector<StateField> stateFields() const {
		const size_t valuesSize = static_cast<size_t>(count_) * program_.variableCount * sizeof(int64_t);
		return { { "values", values_.data, valuesSize }, { "previous", previous_.data, valuesSize },
			{ "rewards", rewards_, count_ * sizeof(float) }, { "dones", dones_, static_cast<size_t>(count_) } };
	}

	static void validateShape(const py::array& array, int columns, py::ssize_t minimum, py::ssize_t maximum) {
		if (array.ndim() != 2 || array.shape(1) != columns || array.shape(0) < minimum || array.shape(0) > maximum) {
			throw std::invalid_argument("Invalid GPU scenario program shape");
		}
	}

	static void validateTerm(const int64_t* term, int variables, bool timeAllowed) {
		if (term[0] < (timeAllowed ? -1 : 0) || term[0] >= variables ||
			term[1] < 0 || term[1] > 1 || term[2] < 0 || term[2] > 12 ||
			term[3] < -(int64_t(1) << 62) || term[3] >= (int64_t(1) << 62)) {
			throw std::invalid_argument("Invalid GPU scenario term");
		}
	}

	int count_, stride_, device_;
	bool hasDecimal_ = false;
	Retro::Gpu::ScenarioProgram program_{};
	Buffer<int64_t> variables_, rewardTerms_, doneTerms_, values_, previous_, scratch_;
	int scratchRows_ = 0;
	Buffer<float> weights_;
	Buffer<uint8_t> stepResults_, resetMask_, actions_, zeroFlags_;
	float* rewards_;
	uint8_t* dones_;
	Buffer<unsigned> actionError_;
};

}

PYBIND11_MODULE(_gpu_cuda, module) {
	Retro::Gpu::bindGpuAbi(module);
	module.def("export_dlpack", &Retro::Gpu::exportDlpack);
	module.def("view_device", &Retro::Gpu::viewDevice);
	py::class_<Retro::Gpu::ImageProcessor>(module, "ImageProcessor")
		.def(py::init<int, int, int>())
		.def("process", &Retro::Gpu::ImageProcessor::process, py::arg("image"), py::arg("indices") = py::none(), py::arg("previous") = py::none())
		.def("download", &Retro::Gpu::ImageProcessor::download);
	py::class_<ActionEncoder>(module, "ActionEncoder")
		.def(py::init<int, Words>())
		.def("encode", &ActionEncoder::encode);
	py::class_<ScenarioBatch>(module, "ScenarioBatch")
		.def(py::init<int, int, Integers, Integers, Floats, Integers>())
		.def("evaluate", &ScenarioBatch::evaluate, py::arg("ram"), py::arg("reset_mask") = py::none())
		.def("download_values", &ScenarioBatch::downloadValues, py::arg("indices") = py::none())
		.def("download_step_results", &ScenarioBatch::downloadStepResults)
		.def("results", &ScenarioBatch::results)
		.def("encode_actions", &ScenarioBatch::encodeActions)
		.def("capture_state", &ScenarioBatch::captureState)
		.def("validate_state", &ScenarioBatch::validateState)
		.def("restore_state", &ScenarioBatch::restoreState, py::arg("state"), py::arg("ram") = py::none())
		.def("pointers", &ScenarioBatch::pointers);
}
