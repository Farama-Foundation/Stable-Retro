#pragma once

#include "batch_cuda.h"
#include <cuda_runtime.h>
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

namespace Retro {
namespace Gpu {

namespace image_detail {

struct Area {
	int first;
	int count;
	float weights[5];
};

inline void check(cudaError_t error) {
	if (error != cudaSuccess)
		throw std::runtime_error(cudaGetErrorString(error));
}

inline std::vector<Area> areas(int source) {
	std::vector<Area> result(84);
	const double scale = double(source) / 84;
	for (int target = 0; target < 84; ++target) {
		const double begin = target * scale;
		const double end = (target + 1) * scale;
		auto& area = result[target];
		area.first = int(std::floor(begin + 1e-9));
		area.count = int(std::ceil(end - 1e-9)) - area.first;
		for (int i = 0; i < area.count; ++i) {
			const int pixel = area.first + i;
			area.weights[i] = float((std::min(end, double(pixel + 1)) - std::max(begin, double(pixel))) / scale);
		}
	}
	return result;
}

__global__ void grayscaleArea84(const unsigned char* input, unsigned char* output,
	int count, const int64_t* lanes, const unsigned char* previous, std::size_t imageStride, std::size_t rowStride, const Area* rows, const Area* columns) {
	const unsigned index = blockIdx.x * blockDim.x + threadIdx.x;
	if (index >= unsigned(count) * 84 * 84)
		return;
	const unsigned lane = index / (84 * 84);
	const unsigned env = lanes ? lanes[lane] : lane;
	const Area& row = rows[(index / 84) % 84];
	const Area& column = columns[index % 84];
	float value = 0;
	for (int y = 0; y < row.count; ++y) {
		const unsigned char* source = input + env * imageStride + (row.first + y) * rowStride + column.first * 3;
		float horizontal = 0;
		for (int x = 0; x < column.count; ++x) {
			// OpenCV's uint8 RGB-to-gray uses 15-bit coefficients and half-up rounding.
			unsigned r = source[0], g = source[1], b = source[2];
			if (previous) {
				const auto* other = previous + (source - input);
				r = max(r, unsigned(other[0]));
				g = max(g, unsigned(other[1]));
				b = max(b, unsigned(other[2]));
			}
			const unsigned gray = (r * 9798u + g * 19235u + b * 3735u + 16384u) >> 15;
			horizontal = __fadd_rn(horizontal, __fmul_rn(float(gray), column.weights[x]));
			source += 3;
		}
		value = __fadd_rn(value, __fmul_rn(horizontal, row.weights[y]));
	}
	output[index] = static_cast<unsigned char>(max(0, min(255, __float2int_rn(value))));
}

}

class ImageProcessor {
public:
	ImageProcessor(int count, int height, int width)
		: m_count(count)
		, m_height(height)
		, m_width(width) {
		const bool qualified = ((height == 144 || height == 210) && width == 160) || (height == 224 && (width == 240 || width == 320));
		if (count < 1 || count > 65536 || !qualified)
			throw std::invalid_argument("gray84 requires qualified 144x160, 210x160, 224x240 or 224x320 RGB images");
		image_detail::check(cudaGetDevice(&m_device));
		try {
			image_detail::check(cudaMalloc(&m_output, std::size_t(count) * 84 * 84));
			image_detail::check(cudaMallocHost(&m_staging, std::size_t(count) * 84 * 84));
			image_detail::check(cudaMalloc(&m_rows, 84 * sizeof(image_detail::Area)));
			image_detail::check(cudaMalloc(&m_columns, 84 * sizeof(image_detail::Area)));
			const auto rows = image_detail::areas(height);
			const auto columns = image_detail::areas(width);
			image_detail::check(cudaMemcpy(m_rows, rows.data(), 84 * sizeof(image_detail::Area), cudaMemcpyHostToDevice));
			image_detail::check(cudaMemcpy(m_columns, columns.data(), 84 * sizeof(image_detail::Area), cudaMemcpyHostToDevice));
		} catch (...) {
			release();
			throw;
		}
	}
	ImageProcessor(const ImageProcessor&) = delete;
	ImageProcessor& operator=(const ImageProcessor&) = delete;
	~ImageProcessor() { release(); }

private:
	struct Source {
		const unsigned char* pointer;
		size_t imageStride, rowStride;
	};

	Source source(const pybind11::object& image) const {
		const auto interface = image.attr("__cuda_array_interface__").cast<pybind11::dict>();
		const auto shape = interface["shape"].cast<std::vector<pybind11::ssize_t>>();
		const auto type = interface["typestr"].cast<std::string>();
		if (shape != std::vector<pybind11::ssize_t>{ m_count, m_height, m_width, 3 } || (type != "|u1" && type != "<u1"))
			throw std::invalid_argument("Expected CUDA uint8 RGB images with the configured shape");
		std::size_t rowStride = m_width * 3;
		std::size_t imageStride = m_height * rowStride;
		if (interface.contains("strides") && !interface["strides"].is_none()) {
			const auto strides = interface["strides"].cast<std::vector<pybind11::ssize_t>>();
			if (strides.size() != 4 || strides[3] != 1 || strides[2] != 3 ||
				strides[1] < m_width * 3 || strides[1] > PTRDIFF_MAX / m_height ||
				strides[0] < strides[1] * m_height || strides[0] > PTRDIFF_MAX / m_count)
				throw std::invalid_argument("Invalid RGB image strides");
			imageStride = strides[0];
			rowStride = strides[1];
		}
		const auto address = interface["data"].cast<pybind11::tuple>()[0].cast<std::uintptr_t>();
		if (!address)
			throw std::invalid_argument("Null CUDA image pointer");
		const auto* pointer = reinterpret_cast<const unsigned char*>(address);
		cudaPointerAttributes attributes{};
		image_detail::check(cudaPointerGetAttributes(&attributes, pointer));
		if (attributes.device != m_device ||
			(attributes.type != cudaMemoryTypeDevice && attributes.type != cudaMemoryTypeManaged))
			throw std::invalid_argument("CUDA images must belong to the processor device");
		waitForProducer(interface);
		return { pointer, imageStride, rowStride };
	}

public:
	std::uintptr_t process(const pybind11::object& image, const pybind11::object& indices, const pybind11::object& previous) {
		check_device();
		const auto rgb = source(image);
		const unsigned char* prior = nullptr;
		if (!previous.is_none()) {
			const auto other = source(previous);
			if (other.imageStride != rgb.imageStride || other.rowStride != rgb.rowStride)
				throw std::invalid_argument("Max pooling requires matching RGB strides");
			prior = other.pointer;
		}
		int count = m_count;
		const int64_t* selected = nullptr;
		if (!indices.is_none()) {
			const auto lanes = laneIndices(indices, m_count);
			count = int(lanes.size());
			if (count) {
				if (!m_lanes)
					image_detail::check(cudaMalloc(&m_lanes, m_count * sizeof(int64_t)));
				image_detail::check(cudaMemcpy(m_lanes, lanes.data(), count * sizeof(int64_t), cudaMemcpyHostToDevice));
				selected = m_lanes;
			}
		}
		if (count)
			image_detail::grayscaleArea84<<<(count * 84 * 84 + 255) / 256, 256>>>(
				rgb.pointer, m_output, count, selected, prior, rgb.imageStride, rgb.rowStride, m_rows, m_columns);
		image_detail::check(cudaGetLastError());
		image_detail::check(cudaStreamSynchronize(nullptr));
		m_processed = count;
		return reinterpret_cast<std::uintptr_t>(m_output);
	}

	pybind11::array_t<unsigned char> download() {
		check_device();
		if (m_processed < 0)
			throw std::runtime_error("Process an image before downloading");
		image_detail::check(cudaMemcpyAsync(m_staging, m_output, bytes(), cudaMemcpyDeviceToHost, nullptr));
		image_detail::check(cudaStreamSynchronize(nullptr));
		pybind11::array_t<unsigned char> result(
			{ pybind11::ssize_t(m_processed), pybind11::ssize_t(84), pybind11::ssize_t(84), pybind11::ssize_t(1) },
			{ pybind11::ssize_t(84 * 84), pybind11::ssize_t(84), pybind11::ssize_t(1), pybind11::ssize_t(1) });
		std::copy(m_staging, m_staging + bytes(), result.mutable_data());
		return result;
	}

private:
	std::size_t bytes() const { return std::size_t(m_processed) * 84 * 84; }
	void check_device() const {
		int current;
		image_detail::check(cudaGetDevice(&current));
		if (current != m_device)
			throw std::runtime_error("CUDA device changed during image processor lifetime");
	}
	void release() {
		int previous = m_device;
		cudaGetDevice(&previous);
		cudaSetDevice(m_device);
		cudaFree(m_lanes);
		cudaFree(m_output);
		cudaFreeHost(m_staging);
		cudaFree(m_rows);
		cudaFree(m_columns);
		cudaSetDevice(previous);
	}
	int m_count, m_height, m_width, m_device = 0;
	int m_processed = -1;
	int64_t* m_lanes = nullptr;
	unsigned char *m_output = nullptr, *m_staging = nullptr;
	image_detail::Area *m_rows = nullptr, *m_columns = nullptr;
};

}
}
