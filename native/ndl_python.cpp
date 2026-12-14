// Python bindings for a few of ndl's filters (pybind11), over NumPy arrays without copying the input.
// Built by enginebuild.py. Callers must pass sensible sizes: server/workspace.py validates them.
//
// Each operation exists for 8-bit and float arrays, in 2D, 3D and 4D: ndl's types are fixed at compile time.

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>

#include <array>
#include <cstdint>
#include <tuple>
#include <type_traits>
#include <vector>

#include "../image.h"
#include "../processing/convolution.h"
#include "../processing/morphology.h"

namespace py = pybind11;

template<class T>
using Array = py::array_t<T, py::array::c_style>;

// Runs fn(source view, destination view) on a DIM-dimensional array, into a new array of the same shape.
// ndl's axis 0 is the fastest-moving one and NumPy's (C order) is the last, so ndl's extent is the shape reversed.
template<int DIM, class In, class Out, class Fn>
Array<Out> apply(const Array<In>& in, Fn fn)
{
	std::array<int, DIM> extent;
	for (int i = 0; i < DIM; i++) extent[i] = static_cast<int>(in.shape(DIM - 1 - i));
	Array<Out> out(std::vector<py::ssize_t>(in.shape(), in.shape() + DIM));
	ndl::Image<In, DIM> src(const_cast<In*>(in.data()), extent); // only ever read
	ndl::Image<Out, DIM> dst(out.mutable_data(), extent);
	{
		py::gil_scoped_release release;
		fn(src, dst);
	}
	return out;
}

template<class Out, class In, class Fn>
Array<Out> byDimension(const Array<In>& in, Fn fn)
{
	if (in.size() == 0) throw py::value_error("The array is empty.");
	if (in.ndim() == 2) return apply<2, In, Out>(in, fn);
	if (in.ndim() == 3) return apply<3, In, Out>(in, fn);
	if (in.ndim() == 4) return apply<4, In, Out>(in, fn);
	throw py::value_error("ndl_native works on 2D, 3D or 4D arrays.");
}

template<class T>
Array<T> gaussianBlur(const Array<T>& in, double sigma)
{
	if (!(sigma > 0)) throw py::value_error("sigma must be above 0.");
	return byDimension<T>(in, [sigma](const auto& src, auto& dst) { ndl::gaussian_blur(src, dst, sigma); });
}

template<class T>
Array<T> medianFilter(const Array<T>& in, int radius)
{
	if (radius < 1) throw py::value_error("radius must be at least 1.");
	return byDimension<T>(in, [radius](const auto& src, auto& dst) {
		constexpr int DIM = std::tuple_size_v<std::decay_t<decltype(src.extent())>>;
		std::array<int, DIM> extent;
		extent.fill(2 * radius + 1);
		std::vector<std::uint8_t> taps(ndl::Image<std::uint8_t, DIM>::size(extent), 1); // a box
		ndl::Image<std::uint8_t, DIM> kernel(taps.data(), extent);
		ndl::median_filter(src, dst, kernel);
	});
}

// 255 where the value is above `value`, else 0.
template<class T>
Array<std::uint8_t> threshold(const Array<T>& in, double value)
{
	return byDimension<std::uint8_t>(in, [value](const auto& src, auto& dst) {
		ndl::threshold(src, dst, static_cast<T>(value), std::uint8_t(255), std::uint8_t(0));
	});
}

template<class T>
void define(py::module_& m)
{
	m.def("gaussian_blur", &gaussianBlur<T>, py::arg("image").noconvert(), py::arg("sigma"));
	m.def("median_filter", &medianFilter<T>, py::arg("image").noconvert(), py::arg("radius"));
	m.def("threshold", &threshold<T>, py::arg("image").noconvert(), py::arg("value"));
}

PYBIND11_MODULE(ndl_native, m)
{
	m.doc() = "A few of ndl's filters, on 2D to 4D uint8 or float32 NumPy arrays.";
	define<std::uint8_t>(m);
	define<float>(m);
}
