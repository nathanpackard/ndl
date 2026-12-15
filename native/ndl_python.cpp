// Python bindings (pybind11) for ndl's image processing and visualization, over NumPy arrays.
// Built by enginebuild.py. They're used by the app's filter buttons and by Python run in the sandbox.
//
// One rule for axes: ndl's axis 0 is the fastest-moving one and NumPy's (C order) is the last, so ndl's extent is
// the NumPy shape reversed. Coordinates and matrices of sample/scatter_add/sample_image are taken in NumPy index
// order and reversed here; CT projection matrices are ndl's own (x, y, z).
//
// ndl's preconditions are asserts, which would end the process: check them here and raise instead.
//
// Every function's docstring starts with its signature, and is listed in `groups` at the end: the assistant and
// the page's list of options are made from those (server/engine.py).

#include <pybind11/complex.h>
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <complex>
#include <cstdint>
#include <string>
#include <type_traits>
#include <utility>
#include <vector>

#include "../image.h"
#include "../imageIO.h"
#include "../imageIO/video_io.h"
#include "../processing/channels.h"
#include "../processing/convolution.h"
#include "../processing/distance_transform.h"
#include "../processing/feature_detection.h"
#include "../processing/fft.h"
#include "../processing/fit.h"
#include "../processing/histogram.h"
#include "../processing/interpolation.h"
#include "../processing/matrix.h"
#include "../processing/morphology.h"
#include "../processing/optical_flow.h"
#include "../processing/projection.h"
#include "../processing/sampling.h"
#include "../processing/summed_area_table.h"
#include "../processing/visualize.h"

namespace py = pybind11;
using namespace pybind11::literals;

template<class T>
using Array = py::array_t<T, py::array::c_style | py::array::forcecast>;
using Doubles = Array<double>;
using Bytes = Array<std::uint8_t>;
using Complex = Array<std::complex<double>>;
template<int D> using Dim = std::integral_constant<int, D>;

static void require(bool ok, const std::string& why)
{
	if (!ok) throw py::value_error(why);
}

// ---- NumPy <-> ndl --------------------------------------------------------------------------------------------

template<int DIM>
std::array<int, DIM> extentOf(const py::array& a)
{
	std::array<int, DIM> extent;
	for (int i = 0; i < DIM; i++) extent[i] = static_cast<int>(a.shape(DIM - 1 - i));
	return extent;
}

// ndl's view of an array. Inputs are only ever read through it.
template<int DIM, class T>
ndl::Image<T, DIM> view(const Array<T>& a)
{
	return ndl::Image<T, DIM>(const_cast<T*>(a.data()), extentOf<DIM>(a));
}

// A new array for an ndl extent (so its NumPy shape is the extent reversed).
template<class T, std::size_t DIM>
Array<T> make(const std::array<int, DIM>& extent)
{
	std::vector<py::ssize_t> shape(extent.rbegin(), extent.rend());
	return Array<T>(shape);
}

static std::vector<py::ssize_t> shapeOf(const py::array& a)
{
	return std::vector<py::ssize_t>(a.shape(), a.shape() + a.ndim());
}

template<class Fn>
py::object byDim(const py::array& a, Fn fn)
{
	require(a.size() > 0, "The array is empty.");
	if (a.ndim() == 2) return fn(Dim<2>{});
	if (a.ndim() == 3) return fn(Dim<3>{});
	require(a.ndim() == 4, "ndl_native works on 2D, 3D or 4D arrays.");
	return fn(Dim<4>{});
}

// Calls fn with the array as the type it is, for the operations that keep the type.
template<class Fn>
py::object byType(const py::array& a, Fn fn)
{
	if (py::isinstance<py::array_t<std::uint8_t>>(a) || py::isinstance<py::array_t<bool>>(a)) return fn(Bytes::ensure(a));
	if (py::isinstance<py::array_t<std::int16_t>>(a)) return fn(Array<std::int16_t>::ensure(a));
	if (py::isinstance<py::array_t<std::uint16_t>>(a)) return fn(Array<std::uint16_t>::ensure(a));
	if (py::isinstance<py::array_t<std::int32_t>>(a)) return fn(Array<std::int32_t>::ensure(a));
	if (py::isinstance<py::array_t<float>>(a)) return fn(Array<float>::ensure(a));
	if (py::isinstance<py::array_t<double>>(a)) return fn(Doubles::ensure(a));
	throw py::type_error("Use a uint8, bool, int16, uint16, int32, float32 or float64 array (see .astype).");
}

// fn(source view, destination view), into a new array of the same shape.
template<class Out, int DIM, class In, class Fn>
py::object into(const Array<In>& in, Fn fn)
{
	auto extent = extentOf<DIM>(in);
	Array<Out> out = make<Out>(extent);
	auto src = view<DIM>(in);
	ndl::Image<Out, DIM> dst(out.mutable_data(), extent);
	fn(src, dst);
	return std::move(out);
}

// The same, for code that doesn't need to know the number of dimensions itself.
template<class Out, class In, class Fn>
py::object same(const Array<In>& in, Fn fn)
{
	return byDim(in, [&](auto d) -> py::object { return into<Out, decltype(d)::value>(in, fn); });
}

static ndl::BorderMode borderOf(const std::string& name)
{
	if (name == "clamp") return ndl::BorderMode::Clamp;
	if (name == "wrap") return ndl::BorderMode::Wrap;
	require(name == "reflect", "border must be \"clamp\", \"wrap\" or \"reflect\".");
	return ndl::BorderMode::Reflect;
}

template<class Fn>
py::object byMethod(const std::string& method, Fn fn)
{
	if (method == "nearest") return fn(ndl::Nearest{});
	if (method == "linear") return fn(ndl::Linear{});
	if (method == "quadratic") return fn(ndl::Quadratic{});
	require(method == "cubic", "method must be \"nearest\", \"linear\", \"quadratic\" or \"cubic\".");
	return fn(ndl::Cubic{});
}

// ---- filters ------------------------------------------------------------------------------------------------

static py::object gaussianBlur(const py::array& image, double sigma, const std::string& border)
{
	require(sigma > 0 && sigma <= 1000, "sigma must be above 0 (and at most 1000).");
	auto mode = borderOf(border);
	return byType(image, [&](auto in) {
		using T = typename decltype(in)::value_type;
		return same<T>(in, [&](auto& src, auto& dst) { ndl::gaussian_blur(src, dst, sigma, mode); });
	});
}

static py::object boxBlur(const py::array& image, int radius, const std::string& border)
{
	require(radius > 0 && radius <= 64, "radius must be 1 to 64.");
	auto mode = borderOf(border);
	return byType(image, [&](auto in) {
		using T = typename decltype(in)::value_type;
		return same<T>(in, [&](auto& src, auto& dst) { ndl::box_blur(src, dst, radius, mode); });
	});
}

static py::object convolve(const Doubles& image, const Doubles& kernel, const std::string& border)
{
	require(kernel.ndim() == image.ndim() && kernel.size() > 0, "The kernel needs as many dimensions as the image.");
	auto mode = borderOf(border);
	return byDim(image, [&](auto d) -> py::object {
		constexpr int DIM = decltype(d)::value;
		auto k = view<DIM>(kernel);
		return into<double, DIM>(image, [&](auto& src, auto& dst) { ndl::convolve(src, dst, k, mode); });
	});
}

static py::object gradient(const Doubles& image, const std::string& border)
{
	auto mode = borderOf(border);
	return byDim(image, [&](auto d) -> py::object {
		constexpr int DIM = decltype(d)::value;
		auto extent = extentOf<DIM>(image);
		std::array<int, DIM + 1> outExtent;
		outExtent[0] = DIM;
		std::copy(extent.begin(), extent.end(), outExtent.begin() + 1);
		Doubles out = make<double>(outExtent);
		auto src = view<DIM>(image);
		ndl::Image<double, DIM + 1> dst(out.mutable_data(), outExtent);
		ndl::gradient(src, dst, mode);
		return std::move(out);
	});
}

static py::object downsample(const py::array& image, int factor, py::object channelAxis, const std::string& border)
{
	require(factor > 1, "factor must be at least 2.");
	auto mode = borderOf(border);
	int ndim = static_cast<int>(image.ndim());
	int channel = -1; // in NumPy's order
	if (!channelAxis.is_none())
	{
		channel = channelAxis.cast<int>();
		if (channel < 0) channel += ndim;
		require(channel >= 0 && channel < ndim, "channel_axis is out of range.");
	}
	return byType(image, [&](auto in) {
		return byDim(in, [&](auto d) -> py::object {
			using T = typename decltype(in)::value_type;
			constexpr int DIM = decltype(d)::value;
			// ndl always leaves one axis alone: with no channel axis, give it one of length 1 to leave alone
			std::array<int, DIM + 1> extent;
			auto inner = extentOf<DIM>(in);
			std::copy(inner.begin(), inner.end(), extent.begin());
			extent[DIM] = 1;
			ndl::Image<T, DIM + 1> src(const_cast<T*>(in.data()), extent);
			auto result = ndl::downsample(src, factor, channel < 0 ? DIM : DIM - 1 - channel, mode);
			auto size = result.extent();
			std::array<int, DIM> outExtent;
			std::copy(size.begin(), size.begin() + DIM, outExtent.begin());
			Array<T> out = make<T>(outExtent);
			std::copy(result.begin(), result.end(), out.mutable_data());
			return std::move(out);
		});
	});
}

static py::object toDisplayable(const Doubles& image, double bias)
{
	return same<std::uint8_t>(image, [&](auto& src, auto& dst) { ndl::to_displayable(src, dst, bias); });
}

// ---- morphology and thresholds ------------------------------------------------------------------------------

// The structuring element: the one given, else a box or cross of the radius.
template<int DIM>
std::pair<std::vector<std::uint8_t>, std::array<int, DIM>> element(int radius, const std::string& shape, py::object kernel)
{
	std::array<int, DIM> extent;
	if (!kernel.is_none())
	{
		Bytes k = Bytes::ensure(kernel);
		require(k && k.ndim() == DIM && k.size() > 0, "The kernel needs as many dimensions as the image.");
		std::vector<std::uint8_t> taps(k.data(), k.data() + k.size());
		require(std::any_of(taps.begin(), taps.end(), [](std::uint8_t v) { return v != 0; }), "The kernel has no taps.");
		return { taps, extentOf<DIM>(k) };
	}
	require(radius >= 1 && radius <= 32, "radius must be 1 to 32.");
	require(shape == "box" || shape == "cross", "shape must be \"box\" or \"cross\".");
	extent.fill(2 * radius + 1);
	double count = 1;
	for (int e : extent) count *= e;
	require(count <= 1e6, "That kernel is too big: use a smaller radius.");
	std::vector<std::uint8_t> taps(static_cast<std::size_t>(count));
	ndl::Image<std::uint8_t, DIM> image(taps.data(), extent);
	if (shape == "box") ndl::make_box_kernel(image);
	else ndl::make_cross_kernel(image);
	return { taps, extent };
}

enum class Morph { Erode, Dilate, Open, Close, Median, Percentile };

static py::object morph(Morph op, const py::array& image, int radius, const std::string& shape,
	const std::string& border, py::object kernel, double percentile = 50)
{
	require(percentile >= 0 && percentile <= 100, "percentile must be 0 to 100.");
	auto mode = borderOf(border);
	return byType(image, [&](auto in) {
		return byDim(in, [&](auto d) -> py::object {
			using T = typename decltype(in)::value_type;
			constexpr int DIM = decltype(d)::value;
			auto taps = element<DIM>(radius, shape, kernel);
			ndl::Image<std::uint8_t, DIM> k(taps.first.data(), taps.second);
			return into<T, DIM>(in, [&](auto& src, auto& dst) {
				ndl::OwnedImage<T, DIM> scratch(src.extent());
				ndl::Image<T, DIM>& between = scratch; // open and close want the destination's own type
				if (op == Morph::Erode) ndl::erode(src, dst, k, mode);
				else if (op == Morph::Dilate) ndl::dilate(src, dst, k, mode);
				else if (op == Morph::Open) ndl::morphological_open(src, dst, between, k, mode);
				else if (op == Morph::Close) ndl::morphological_close(src, dst, between, k, mode);
				else if (op == Morph::Median) ndl::median_filter(src, dst, k, mode);
				else ndl::percentile_filter(src, dst, k, percentile, mode);
			});
		});
	});
}

template<Morph OP>
py::object morphology(const py::array& image, int radius, const std::string& shape, const std::string& border, py::object kernel)
{
	return morph(OP, image, radius, shape, border, kernel);
}

static py::object percentileFilter(const py::array& image, double percentile, int radius, const std::string& shape,
	const std::string& border, py::object kernel)
{
	return morph(Morph::Percentile, image, radius, shape, border, kernel, percentile);
}

// `on` where the value is above `value`, else `off`.
static py::object threshold(const py::array& image, double value, std::uint8_t on, std::uint8_t off)
{
	return byType(image, [&](auto in) {
		return byDim(in, [&](auto d) -> py::object {
			constexpr int DIM = decltype(d)::value;
			auto src = view<DIM>(in);
			Bytes out = make<std::uint8_t>(src.extent());
			auto* to = out.mutable_data();
			const auto* from = in.data();
			// compared as doubles: a threshold outside the image's own type still means what it says
			for (py::ssize_t i = 0; i < in.size(); i++) to[i] = static_cast<double>(from[i]) > value ? on : off;
			return std::move(out);
		});
	});
}

static py::object invert(const py::array& image)
{
	return byType(image, [&](auto in) {
		using T = typename decltype(in)::value_type;
		return same<T>(in, [](auto& src, auto& dst) { ndl::invert(src, dst); });
	});
}

template<bool OTSU>
py::object autoThreshold(const py::array& image, int bins)
{
	require(bins > 1 && bins <= 1 << 20, "bins must be 2 to 1048576.");
	return byType(image, [&](auto in) {
		return byDim(in, [&](auto d) -> py::object {
			auto src = view<decltype(d)::value>(in);
			return py::float_(static_cast<double>(OTSU ? ndl::otsu_threshold(src, bins) : ndl::two_means_threshold(src, bins)));
		});
	});
}

// ---- distances, FFT, tables ---------------------------------------------------------------------------------

static py::object distanceTransform(const Doubles& image, const std::string& to, bool squared)
{
	require(to == "background" || to == "foreground", "to must be \"background\" or \"foreground\".");
	auto side = to == "background" ? ndl::DistanceSide::ToBackground : ndl::DistanceSide::ToForeground;
	return same<double>(image, [&](auto& src, auto& dst) {
		if (squared) ndl::distance_transform_squared(src, dst, side);
		else ndl::distance_transform(src, dst, side);
	});
}

static py::object signedDistance(const Doubles& image)
{
	return same<double>(image, [](auto& src, auto& dst) { ndl::distance_transform_signed(src, dst); });
}

static py::object fourier(const Complex& image, bool inverse)
{
	for (int i = 0; i < image.ndim(); i++)
	{
		int n = static_cast<int>(image.shape(i));
		bool powerOfTwo = (n & (n - 1)) == 0;
		require(n <= (powerOfTwo ? 8192 : 4096), "fftn: sides can be up to 4096, or 8192 if a power of two.");
	}
	return same<std::complex<double>>(image, [&](auto& src, auto& dst) { ndl::fft::fftn(src, dst, inverse); });
}

static py::object fftn(const Complex& image) { return fourier(image, false); }
static py::object ifftn(const Complex& image) { return fourier(image, true); }

static py::object fftshift(const py::array& image)
{
	if (image.dtype().kind() == 'c')
		return same<std::complex<double>>(Complex::ensure(image), [](auto& src, auto& dst) { ndl::fft::fftshift(src, dst); });
	return byType(image, [&](auto in) {
		using T = typename decltype(in)::value_type;
		return same<T>(in, [](auto& src, auto& dst) { ndl::fft::fftshift(src, dst); });
	});
}

static py::object summedAreaTable(const Doubles& image)
{
	return same<double>(image, [](auto& src, auto& dst) { ndl::summed_area_table(src, dst); });
}

static py::object rectangleSum(const Doubles& table, const std::vector<int>& low, const std::vector<int>& high)
{
	return byDim(table, [&](auto d) -> py::object {
		constexpr int DIM = decltype(d)::value;
		require(low.size() == DIM && high.size() == DIM, "low and high need one index per axis.");
		std::array<int, DIM> c0, c1;
		for (int i = 0; i < DIM; i++)
		{
			int a = DIM - 1 - i;
			require(low[a] >= 0 && low[a] <= high[a] && high[a] < table.shape(a), "low and high must be inside the image, low first.");
			c0[i] = low[a];
			c1[i] = high[a];
		}
		auto src = view<DIM>(table);
		return py::float_(ndl::rectangle_sum(src, c0, c1));
	});
}

// ---- histograms, statistics, fits ---------------------------------------------------------------------------

static py::object histogram(const Doubles& image, int bins)
{
	require(bins > 0 && bins <= 1 << 20, "bins must be 1 to 1048576.");
	return byDim(image, [&](auto d) -> py::object {
		auto src = view<decltype(d)::value>(image);
		ndl::Histogram<1> h(src, bins);
		std::vector<std::size_t> counts(bins);
		for (int b = 0; b < bins; b++) counts[b] = h.count(b);
		return py::make_tuple(py::array_t<std::size_t>(counts.size(), counts.data()), h.lo()[0], h.hi()[0]);
	});
}

static py::object jointHistogram(const Doubles& a, const Doubles& b, int binsA, int binsB)
{
	require(shapeOf(a) == shapeOf(b), "The two images need the same shape.");
	require(binsA > 0 && binsB > 0 && binsA <= 4096 && binsB <= 4096, "bins must be 1 to 4096.");
	return byDim(a, [&](auto d) -> py::object {
		constexpr int DIM = decltype(d)::value;
		auto first = view<DIM>(a);
		auto second = view<DIM>(b);
		std::array<const ndl::Image<double, DIM>*, 2> both{ &first, &second };
		ndl::Histogram<2> h({ binsA, binsB }, both);
		py::array_t<std::size_t> out({ binsA, binsB });
		auto at = out.mutable_unchecked<2>();
		for (int i = 0; i < binsA; i++)
			for (int j = 0; j < binsB; j++) at(i, j) = h.count({ i, j });
		return std::move(out);
	});
}

static py::object histogramEqualize(const py::array& image, int bins)
{
	require(bins > 0 && bins <= 1 << 20, "bins must be 1 to 1048576.");
	return byType(image, [&](auto in) {
		using T = typename decltype(in)::value_type;
		return same<T>(in, [&](auto& src, auto& dst) { ndl::histogram_equalize(src, dst, bins); });
	});
}

static double percentileOf(const Doubles& image, double p)
{
	require(image.size() > 0 && p >= 0 && p <= 100, "Give a non-empty array and a percentile from 0 to 100.");
	std::array<int, 1> extent{ static_cast<int>(image.size()) };
	ndl::Image<double, 1> src(const_cast<double*>(image.data()), extent);
	return ndl::percentile(src, p);
}

template<int DEGREE>
py::object fitOf(const std::vector<double>& x, const std::vector<double>& y)
{
	auto fit = ndl::polynomial_fit<DEGREE>(static_cast<int>(x.size()), x.begin(), y.begin());
	std::vector<double> c(fit.coefficients.begin(), fit.coefficients.end());
	return py::make_tuple(c, fit.residualStdDev);
}

static py::object polynomialFit(const std::vector<double>& x, const std::vector<double>& y, int degree)
{
	require(degree >= 1 && degree <= 5, "degree must be 1 to 5.");
	require(x.size() == y.size() && x.size() > static_cast<std::size_t>(degree), "x and y need the same length, above the degree.");
	switch (degree)
	{
		case 1: return fitOf<1>(x, y);
		case 2: return fitOf<2>(x, y);
		case 3: return fitOf<3>(x, y);
		case 4: return fitOf<4>(x, y);
		default: return fitOf<5>(x, y);
	}
}

// ---- resampling ---------------------------------------------------------------------------------------------

// (N, ndim) points in NumPy index order, as ndl coordinates.
template<int DIM>
std::vector<std::array<double, DIM>> points(const Doubles& positions)
{
	require(positions.ndim() == 2 && positions.shape(1) == DIM, "positions must have shape (N, image.ndim).");
	std::vector<std::array<double, DIM>> out(positions.shape(0));
	auto at = positions.unchecked<2>();
	for (py::ssize_t n = 0; n < positions.shape(0); n++)
		for (int i = 0; i < DIM; i++)
		{
			double v = at(n, DIM - 1 - i);
			require(std::abs(v) < 1e9, "positions must be finite and near the image.");
			out[n][i] = v;
		}
	return out;
}

static py::object sample(const Doubles& image, const Doubles& positions, const std::string& method, const std::string& border)
{
	auto mode = borderOf(border);
	return byDim(image, [&](auto d) -> py::object {
		constexpr int DIM = decltype(d)::value;
		auto src = view<DIM>(image);
		auto where = points<DIM>(positions);
		return byMethod(method, [&](auto interpolator) -> py::object {
			Doubles out(static_cast<py::ssize_t>(where.size()));
			auto* to = out.mutable_data();
			for (std::size_t n = 0; n < where.size(); n++) to[n] = ndl::sample(src, where[n], interpolator, mode);
			return std::move(out);
		});
	});
}

static py::object scatterAdd(const Doubles& image, const Doubles& positions, const Doubles& values,
	const std::string& method, const std::string& border)
{
	auto mode = borderOf(border);
	return byDim(image, [&](auto d) -> py::object {
		constexpr int DIM = decltype(d)::value;
		auto where = points<DIM>(positions);
		require(values.size() == static_cast<py::ssize_t>(where.size()), "Give one value per position.");
		Doubles out = make<double>(extentOf<DIM>(image));
		std::copy(image.data(), image.data() + image.size(), out.mutable_data());
		ndl::Image<double, DIM> dst(out.mutable_data(), extentOf<DIM>(image));
		return byMethod(method, [&](auto interpolator) -> py::object {
			for (std::size_t n = 0; n < where.size(); n++) ndl::scatter_add(dst, where[n], values.data()[n], interpolator, mode);
			return out;
		});
	});
}

static py::object sampleImage(const Doubles& image, const Doubles& matrix, py::object shape, const std::string& method,
	bool antialias, const std::string& border)
{
	auto mode = borderOf(border);
	return byDim(image, [&](auto d) -> py::object {
		constexpr int DIM = decltype(d)::value;
		constexpr int N = DIM + 1;
		require(matrix.ndim() == 2 && matrix.shape(0) == N && matrix.shape(1) == N, "matrix must be (ndim+1) x (ndim+1).");
		auto at = matrix.unchecked<2>();
		auto flip = [](int i) { return i < DIM ? DIM - 1 - i : i; };
		ndl::Matrix<double, N> m;
		for (int r = 0; r < N; r++)
			for (int c = 0; c < N; c++) m(r, c) = at(flip(r), flip(c));
		std::array<int, DIM> extent = extentOf<DIM>(image);
		if (!shape.is_none())
		{
			auto wanted = shape.cast<std::vector<int>>();
			require(wanted.size() == DIM, "shape needs one size per axis.");
			double count = 1;
			for (int i = 0; i < DIM; i++)
			{
				extent[i] = wanted[DIM - 1 - i];
				require(extent[i] >= 1 && extent[i] <= 8192, "Each size must be 1 to 8192.");
				count *= extent[i];
			}
			require(count <= 1 << 27, "That output is too big.");
		}
		Doubles out = make<double>(extent);
		auto src = view<DIM>(image);
		ndl::Image<double, DIM> dst(out.mutable_data(), extent);
		return byMethod(method, [&](auto interpolator) -> py::object {
			ndl::sample_image(src, dst, m, interpolator, antialias, mode);
			return out;
		});
	});
}

// ---- motion and keypoints -----------------------------------------------------------------------------------

template<class Fn>
py::object flowOf(const Doubles& first, const Doubles& second, Fn fn)
{
	require(shapeOf(first) == shapeOf(second), "The two frames need the same shape.");
	return byDim(first, [&](auto d) -> py::object {
		constexpr int DIM = decltype(d)::value;
		std::array<int, DIM + 1> extent;
		extent[0] = DIM;
		auto frame = extentOf<DIM>(first);
		std::copy(frame.begin(), frame.end(), extent.begin() + 1);
		Doubles out = make<double>(extent);
		auto a = view<DIM>(first);
		auto b = view<DIM>(second);
		ndl::Image<double, DIM + 1> flow(out.mutable_data(), extent);
		return fn(a, b, flow, out);
	});
}

static py::object lucasKanade(const Doubles& first, const Doubles& second, int radius, const std::string& border)
{
	require(radius > 0 && radius <= 64, "window_radius must be 1 to 64.");
	auto mode = borderOf(border);
	return flowOf(first, second, [&](auto& a, auto& b, auto& flow, Doubles& out) -> py::object {
		ndl::lucas_kanade_flow(a, b, flow, radius, mode);
		return out;
	});
}

static void checkKeypointSettings(int scales, double sigma0, int cells)
{
	require(scales >= 4 && scales <= 12, "scales must be 4 to 12.");
	require(sigma0 > 0 && sigma0 <= 32, "sigma0 must be above 0, at most 32.");
	require(cells >= 1 && cells <= 8, "cells must be 1 to 8.");
}

static py::object siftFlow(const Doubles& first, const Doubles& second, int scales, double sigma0, double contrast,
	int cells, double ratio)
{
	checkKeypointSettings(scales, sigma0, cells);
	return flowOf(first, second, [&](auto& a, auto& b, auto& flow, Doubles& out) -> py::object {
		std::size_t matches = ndl::sift_flow(a, b, flow, scales, sigma0, contrast, cells, ratio);
		return py::make_tuple(out, matches);
	});
}

static py::object detectKeypoints(const Doubles& image, int scales, double sigma0, double contrast)
{
	checkKeypointSettings(scales, sigma0, 1);
	return byDim(image, [&](auto d) -> py::object {
		constexpr int DIM = decltype(d)::value;
		auto src = view<DIM>(image);
		py::list out;
		for (const auto& k : ndl::detect_keypoints(src, scales, sigma0, contrast))
		{
			std::vector<int> position(k.position.rbegin(), k.position.rend());
			out.append(py::dict("position"_a = position, "scale"_a = k.scale, "response"_a = k.response));
		}
		return std::move(out);
	});
}

static py::object computeDescriptors(const Doubles& image, const py::list& keypoints, int cells)
{
	checkKeypointSettings(4, 1, cells);
	return byDim(image, [&](auto d) -> py::object {
		constexpr int DIM = decltype(d)::value;
		std::vector<ndl::Keypoint<DIM>> found;
		for (const auto& item : keypoints)
		{
			auto k = item.cast<py::dict>();
			auto position = k["position"].cast<std::vector<int>>();
			require(position.size() == DIM, "A keypoint's position needs one index per axis.");
			ndl::Keypoint<DIM> point{};
			for (int i = 0; i < DIM; i++)
			{
				point.position[i] = position[DIM - 1 - i];
				require(point.position[i] >= 0 && point.position[i] < image.shape(DIM - 1 - i), "A keypoint is outside the image.");
			}
			point.scale = k["scale"].cast<double>();
			require(point.scale > 0 && point.scale <= 64, "A keypoint's scale must be above 0, at most 64.");
			found.push_back(point);
		}
		auto src = view<DIM>(image);
		auto descriptors = ndl::compute_descriptors(src, found, cells);
		py::ssize_t length = 2 * DIM;
		for (int i = 0; i < DIM; i++) length *= cells;
		Doubles out({ static_cast<py::ssize_t>(descriptors.size()), length });
		for (std::size_t i = 0; i < descriptors.size(); i++)
			std::copy(descriptors[i].begin(), descriptors[i].end(), out.mutable_data() + i * length);
		return std::move(out);
	});
}

static py::list matchDescriptors(const Doubles& first, const Doubles& second, double ratio)
{
	require(first.ndim() == 2 && second.ndim() == 2 && first.shape(1) == second.shape(1), "Give two (N, length) arrays of the same length.");
	auto rows = [](const Doubles& a) {
		std::vector<ndl::Descriptor> out;
		for (py::ssize_t i = 0; i < a.shape(0); i++) out.emplace_back(a.data() + i * a.shape(1), a.data() + (i + 1) * a.shape(1));
		return out;
	};
	py::list out;
	for (const auto& m : ndl::match_descriptors(rows(first), rows(second), ratio)) out.append(py::make_tuple(m.index0, m.index1, m.distance));
	return out;
}

// ---- drawing and color --------------------------------------------------------------------------------------

static void checkFlow2d(const Doubles& flow)
{
	require(flow.ndim() == 3 && flow.shape(2) == 2 && flow.size() > 0, "flow must have shape (height, width, 2).");
}

static py::object flowMagnitude(const Doubles& flow)
{
	require((flow.ndim() == 3 || flow.ndim() == 4) && flow.size() > 0, "flow must have shape image.shape + (ndim,).");
	auto run = [&](auto d) -> py::object {
		constexpr int DIM = decltype(d)::value;
		auto src = view<DIM>(flow);
		std::array<int, DIM - 1> extent;
		for (int i = 0; i < DIM - 1; i++) extent[i] = src.extent()[i + 1];
		Doubles out = make<double>(extent);
		ndl::Image<double, DIM - 1> dst(out.mutable_data(), extent);
		ndl::flow_magnitude(src, dst);
		return std::move(out);
	};
	return flow.ndim() == 3 ? run(Dim<3>{}) : run(Dim<4>{});
}

static Bytes flowToColor(const Doubles& flow, double cap)
{
	checkFlow2d(flow);
	auto src = view<3>(flow);
	std::array<int, 3> extent{ 3, src.extent()[1], src.extent()[2] };
	Bytes out = make<std::uint8_t>(extent);
	ndl::Image<std::uint8_t, 3> dst(out.mutable_data(), extent);
	ndl::flow_to_color(src, dst, std::uint8_t(255), cap);
	return out;
}

static Bytes flowToArrows(const Doubles& flow, py::object background, int spacing, std::array<std::uint8_t, 3> color, double cap)
{
	checkFlow2d(flow);
	require(spacing > 0, "spacing must be at least 1.");
	auto src = view<3>(flow);
	std::array<int, 3> extent{ 3, src.extent()[1], src.extent()[2] };
	Bytes out = make<std::uint8_t>(extent);
	std::fill(out.mutable_data(), out.mutable_data() + out.size(), std::uint8_t(0));
	if (!background.is_none())
	{
		Bytes under = Bytes::ensure(background);
		require(under && shapeOf(under) == shapeOf(out), "background must be uint8 of shape (height, width, 3).");
		std::copy(under.data(), under.data() + under.size(), out.mutable_data());
	}
	ndl::Image<std::uint8_t, 3> dst(out.mutable_data(), extent);
	ndl::flow_to_arrows(src, dst, spacing, color, cap);
	return out;
}

static Bytes barChart(const Doubles& values, int width, int height)
{
	require(values.ndim() == 1 && values.size() > 0, "values must be a non-empty 1D array.");
	require(width > 0 && height > 0 && width <= 1024 && height <= 1024, "width and height must be 1 to 1024.");
	ndl::Image<double, 1> src(const_cast<double*>(values.data()), { static_cast<int>(values.size()) });
	std::array<int, 2> extent{ width, height };
	Bytes out = make<std::uint8_t>(extent);
	ndl::Image<std::uint8_t, 2> dst(out.mutable_data(), extent);
	ndl::bar_chart(src, dst, std::uint8_t(255), std::uint8_t(0));
	return out;
}

static Bytes heatmap(const Doubles& image, double low, double high)
{
	require(image.ndim() == 2 && image.size() > 0, "heatmap takes a 2D array.");
	require(low >= 0 && low <= high && high <= 100, "low and high are percentiles from 0 to 100, low first.");
	auto src = view<2>(image);
	Bytes out = make<std::uint8_t>(src.extent());
	ndl::Image<std::uint8_t, 2> dst(out.mutable_data(), src.extent());
	ndl::windowed_heatmap(src, dst, low, high, std::uint8_t(255));
	return out;
}

static py::object reduceChannels(const Doubles& image, const std::string& mode)
{
	require(image.ndim() >= 2 && image.size() > 0, "The last axis holds the channels: give at least 2D.");
	int channels = static_cast<int>(image.shape(image.ndim() - 1));
	int results = ndl::channelReductionOutputCount(mode);
	std::vector<py::ssize_t> shape(image.shape(), image.shape() + image.ndim() - 1);
	if (results > 1) shape.push_back(results);
	Doubles out(shape);
	double value[3];
	py::ssize_t pixels = image.size() / channels;
	for (py::ssize_t i = 0; i < pixels; i++)
	{
		ndl::reduceChannels(image.data() + i * channels, channels, mode, value); // throws for a wrong mode
		std::copy(value, value + results, out.mutable_data() + i * results);
	}
	return std::move(out);
}

// ---- projection (CT) ----------------------------------------------------------------------------------------

template<int D>
std::vector<ndl::ProjectionMatrix<double, D>> geometryOf(const Doubles& geometry)
{
	require(geometry.ndim() == 3 && geometry.shape(0) > 0 && geometry.shape(1) == D && geometry.shape(2) == D + 1,
		"geometry must have shape (views, D, D+1) for a D-dimensional volume.");
	std::vector<ndl::ProjectionMatrix<double, D>> out;
	for (py::ssize_t v = 0; v < geometry.shape(0); v++) out.emplace_back(geometry.data() + v * D * (D + 1));
	return out;
}

template<class Fn>
py::object byScanner(py::ssize_t ndim, Fn fn)
{
	if (ndim == 2) return fn(Dim<2>{});
	require(ndim == 3, "Projection works on 2D or 3D volumes.");
	return fn(Dim<3>{});
}

template<int N>
std::array<int, N> sizesOf(const std::vector<int>& shape)
{
	require(shape.size() == N, "Wrong number of sizes.");
	std::array<int, N> extent;
	double count = 1;
	for (int i = 0; i < N; i++)
	{
		extent[i] = shape[N - 1 - i];
		require(extent[i] >= 1 && extent[i] <= 2048, "Each size must be 1 to 2048.");
		count *= extent[i];
	}
	require(count <= 1 << 26, "That's too big.");
	return extent;
}

static py::object forwardProject(const Doubles& volume, const Doubles& geometry, const std::vector<int>& detector,
	const std::string& method, bool antialias, double step)
{
	require(step >= 0.05, "step must be at least 0.05.");
	return byScanner(volume.ndim(), [&](auto d) -> py::object {
		constexpr int D = decltype(d)::value;
		auto views = geometryOf<D>(geometry);
		auto det = sizesOf<D - 1>(detector);
		std::array<int, D> extent;
		extent[0] = static_cast<int>(views.size());
		std::copy(det.begin(), det.end(), extent.begin() + 1);
		Doubles out = make<double>(extent);
		auto src = view<D>(volume);
		ndl::Image<double, D> sinogram(out.mutable_data(), extent);
		return byMethod(method, [&](auto interpolator) -> py::object {
			ndl::forward_project(src, sinogram, views, interpolator, antialias, step);
			return out;
		});
	});
}

static py::object backProject(const Doubles& sinogram, const Doubles& geometry, const std::vector<int>& shape,
	const std::string& method, bool antialias, double step)
{
	require(step >= 0.05, "step must be at least 0.05.");
	return byScanner(sinogram.ndim(), [&](auto d) -> py::object {
		constexpr int D = decltype(d)::value;
		auto views = geometryOf<D>(geometry);
		auto src = view<D>(sinogram);
		require(src.extent()[0] == static_cast<int>(views.size()), "The sinogram's last axis must have one entry per view.");
		auto extent = sizesOf<D>(shape);
		Doubles out = make<double>(extent);
		ndl::Image<double, D> volume(out.mutable_data(), extent);
		return byMethod(method, [&](auto interpolator) -> py::object {
			ndl::back_project(src, volume, views, interpolator, antialias, step);
			return out;
		});
	});
}

static py::object maxDensityBound(const Doubles& sinogram, const Doubles& geometry, const std::vector<int>& shape, double step)
{
	require(step >= 0.05, "step must be at least 0.05.");
	return byScanner(sinogram.ndim(), [&](auto d) -> py::object {
		constexpr int D = decltype(d)::value;
		auto views = geometryOf<D>(geometry);
		auto src = view<D>(sinogram);
		require(src.extent()[0] == static_cast<int>(views.size()), "The sinogram's last axis must have one entry per view.");
		auto extent = sizesOf<D>(shape);
		Doubles out = make<double>(extent);
		ndl::Image<double, D> bound(out.mutable_data(), extent);
		ndl::max_density_bound(src, bound, views, step);
		return std::move(out);
	});
}

template<int D>
ndl::Matrix<double, D> rotationOf(const Doubles& rotation)
{
	ndl::Matrix<double, D> m;
	auto at = rotation.unchecked<2>();
	for (int r = 0; r < D; r++)
		for (int c = 0; c < D; c++) m(r, c) = at(r, c);
	return m;
}

template<int D>
Doubles matrixOut(const ndl::ProjectionMatrix<double, D>& m)
{
	Doubles out({ D, D + 1 });
	std::copy(m.data(), m.data() + D * (D + 1), out.mutable_data());
	return out;
}

static bool square(const Doubles& m, int d) { return m.ndim() == 2 && m.shape(0) == d && m.shape(1) == d; }

static py::object parallelMatrix(const Doubles& rotation, const std::vector<double>& translation)
{
	return byScanner(rotation.ndim() == 2 ? rotation.shape(0) : 0, [&](auto d) -> py::object {
		constexpr int D = decltype(d)::value;
		require(square(rotation, D) && translation.size() == D - 1, "Give a D x D rotation and D-1 translations.");
		std::array<double, D - 1> t;
		std::copy(translation.begin(), translation.end(), t.begin());
		ndl::ProjectionMatrix<double, D> m;
		ndl::make_parallel_projection_matrix(m, rotationOf<D>(rotation), t);
		return matrixOut<D>(m);
	});
}

static py::object coneBeamMatrix(const std::vector<double>& source, const Doubles& rotation, double focalLength)
{
	return byScanner(static_cast<py::ssize_t>(source.size()), [&](auto d) -> py::object {
		constexpr int D = decltype(d)::value;
		require(square(rotation, D), "rotation must be D x D, like the source's D coordinates.");
		std::array<double, D> at;
		std::copy(source.begin(), source.end(), at.begin());
		ndl::ProjectionMatrix<double, D> m;
		ndl::make_cone_beam_projection_matrix(m, at, rotationOf<D>(rotation), focalLength);
		return matrixOut<D>(m);
	});
}

// ---- files (ndl's own readers and writers) ------------------------------------------------------------------
// The app only calls these inside its sandbox, on a copy of the file the person opened.

static py::object loadImage(const std::string& path)
{
	std::array<int, 3> extent;
	std::vector<std::uint8_t> data = ndl::image_io::load(path, extent);
	require(extent[0] > 0 && data.size() == static_cast<std::size_t>(extent[0]) * extent[1] * extent[2] && !data.empty(),
		"The picture couldn't be read.");
	Bytes out = make<std::uint8_t>(extent); // (height, width, channels)
	std::copy(data.begin(), data.end(), out.mutable_data());
	return std::move(out);
}

template<class T>
py::object nrrdAs(const std::string& path)
{
	T* data = nullptr;
	std::vector<int> sizes;
	require(NRRD::load<T>(path, &data, &sizes) && data, "The NRRD couldn't be read (only raw, unpacked data is supported).");
	std::vector<py::ssize_t> shape(sizes.rbegin(), sizes.rend());
	Array<T> out(shape);
	std::copy(data, data + out.size(), out.mutable_data());
	delete[] data;
	return std::move(out);
}

static py::object loadNrrd(const std::string& path)
{
	std::string type = NRRD::getDataType(path);
	if (type == "char") return nrrdAs<char>(path);
	if (type == "unsigned char") return nrrdAs<unsigned char>(path);
	if (type == "short") return nrrdAs<short>(path);
	if (type == "unsigned short") return nrrdAs<unsigned short>(path);
	if (type == "int") return nrrdAs<int>(path);
	if (type == "unsigned int") return nrrdAs<unsigned int>(path);
	if (type == "float") return nrrdAs<float>(path);
	require(type == "double", "The NRRD's type isn't supported.");
	return nrrdAs<double>(path);
}

template<class T>
py::object dicomAs(const std::string& path)
{
	std::array<int, 3> extent;
	std::vector<T> data = ndl::image_io::load_dicom<T>(path, extent);
	require(!data.empty(), "The DICOM file holds no picture.");
	std::vector<py::ssize_t> shape{ extent[2], extent[1], extent[0] };
	Array<T> out(shape);
	std::copy(data.begin(), data.end(), out.mutable_data());
	return std::move(out);
}

// (frames, rows, columns) of stored values, and the slope and intercept that turn them into real ones.
static py::object loadDicom(const std::string& path)
{
	using namespace ndl;
	using namespace ndl::image_io;
	dicom info;
	require(info.load_from_file(path), "The DICOM file couldn't be read (compressed pictures aren't supported).");
	int bits = static_cast<int>(info.get_bit_count());
	bool isSigned = info.pixel_representation() != 0;
	require(bits == 8 || bits == 16 || bits == 32, "Only 8, 16 and 32 bit DICOM pictures are supported.");
	py::object values = bits == 8 ? dicomAs<std::uint8_t>(path)
		: bits == 32 ? dicomAs<std::int32_t>(path)
		: isSigned ? dicomAs<std::int16_t>(path) : dicomAs<std::uint16_t>(path);
	return py::make_tuple(values, static_cast<double>(info.rescale_slope()), static_cast<double>(info.rescale_intercept()));
}

// .nrrd keeps any type and size; .png and .bmp take uint8 pictures, gray (H,W) or color (H,W,3 or 4).
static void save(const py::array& image, const std::string& path)
{
	std::string extension = path.substr(path.find_last_of('.') + 1);
	if (extension == "nrrd")
	{
		byType(image, [&](auto in) {
			std::vector<int> sizes;
			for (py::ssize_t i = in.ndim(); i-- > 0;) sizes.push_back(static_cast<int>(in.shape(i)));
			require(NRRD::save(path, in.data(), static_cast<int>(sizes.size()), sizes.data()), "The NRRD couldn't be written.");
			return py::object(py::none());
		});
		return;
	}
	require(extension == "png" || extension == "bmp", "Save as .png, .bmp or .nrrd.");
	require(py::isinstance<py::array_t<std::uint8_t>>(image), "A picture file needs uint8 values.");
	Bytes in = Bytes::ensure(image);
	if (in.ndim() == 2)
	{
		auto src = view<2>(in);
		ndl::image_io::save(src, path);
		return;
	}
	require(in.ndim() == 3 && (in.shape(2) == 3 || in.shape(2) == 4), "A picture file takes (height, width) or (height, width, 3).");
	auto src = view<3>(in);
	ndl::image_io::save(src, path);
}

// Video is decoded by the system's ffmpeg (ndl's load_video); writing H.264 MP4 is ndl's own.
static py::object loadVideo(const std::string& path, int width)
{
	std::array<int, 4> extent;
	std::vector<std::uint8_t> data = ndl::image_io::load_video(path, extent, width);
	require(!data.empty(), "The video holds no frames.");
	Bytes out = make<std::uint8_t>(extent); // (frames, height, width, 3)
	std::copy(data.begin(), data.end(), out.mutable_data());
	return std::move(out);
}

static void saveVideo(const Bytes& frames, const std::string& path, int fps)
{
	require(frames.ndim() == 4 && frames.shape(3) == 3, "A video takes uint8 (frames, height, width, 3).");
	require(fps >= 1 && fps <= 240, "fps must be 1 to 240.");
	auto src = view<4>(frames);
	ndl::image_io::save_video(src, path, fps);
}

// ---------------------------------------------------------------------------------------------------------------

PYBIND11_MODULE(ndl_native, m)
{
	m.doc() = "ndl's image processing and visualization, on NumPy arrays.";
	py::options options;
	options.disable_function_signatures(); // each docstring states its own
	const auto none = py::none();
	const std::string clamp = "clamp", reflect = "reflect", linear = "linear", box = "box";
	auto border = py::arg("border") = clamp;

	m.def("gaussian_blur", &gaussianBlur, "image"_a, "sigma"_a, border,
		"gaussian_blur(image, sigma, border='clamp') -> same type");
	m.def("box_blur", &boxBlur, "image"_a, "radius"_a, border, "box_blur(image, radius, border='clamp') -> same type");
	m.def("convolve", &convolve, "image"_a, "kernel"_a, border,
		"convolve(image, kernel, border='clamp') -> float64. kernel has image.ndim axes");
	m.def("gradient", &gradient, "image"_a, py::arg("border") = reflect,
		"gradient(image, border='reflect') -> float64 image.shape+(ndim,). [...,0] is along the LAST axis (x)");
	m.def("downsample", &downsample, "image"_a, "factor"_a, "channel_axis"_a = none, border,
		"downsample(image, factor, channel_axis=None, border='clamp') -> same type, block averages");
	m.def("to_displayable", &toDisplayable, "image"_a, "bias"_a = 0.0,
		"to_displayable(image, bias=0) -> uint8, image+bias clipped to 0..255");

	auto morphed = [&](const char* name, auto fn) {
		std::string doc = std::string(name) + "(image, radius=1, shape='box'|'cross', border='clamp', kernel=None) -> same type";
		m.def(name, fn, "image"_a, "radius"_a = 1, "shape"_a = box, border, "kernel"_a = none, doc.c_str());
	};
	morphed("erode", &morphology<Morph::Erode>);
	morphed("dilate", &morphology<Morph::Dilate>);
	morphed("morphological_open", &morphology<Morph::Open>);
	morphed("morphological_close", &morphology<Morph::Close>);
	morphed("median_filter", &morphology<Morph::Median>);
	m.def("percentile_filter", &percentileFilter, "image"_a, "percentile"_a, "radius"_a = 1, "shape"_a = box, border,
		"kernel"_a = none, "percentile_filter(image, percentile, radius=1, shape='box', border='clamp', kernel=None) -> same type");

	m.def("threshold", &threshold, "image"_a, "value"_a, "on"_a = 255, "off"_a = 0,
		"threshold(image, value, on=255, off=0) -> uint8, `on` where image > value");
	m.def("otsu_threshold", &autoThreshold<true>, "image"_a, "bins"_a = 256, "otsu_threshold(image, bins=256) -> float");
	m.def("two_means_threshold", &autoThreshold<false>, "image"_a, "bins"_a = 256,
		"two_means_threshold(image, bins=256) -> float");
	m.def("invert", &invert, "image"_a, "invert(image) -> same type, logical not: 1 where 0, else 0");

	m.def("distance_transform", &distanceTransform, "image"_a, "to"_a = "background", "squared"_a = false,
		"distance_transform(image, to='background'|'foreground', squared=False) -> float64. Foreground is nonzero");
	m.def("distance_transform_signed", &signedDistance, "image"_a,
		"distance_transform_signed(image) -> float64, positive inside, negative outside");
	m.def("fftn", &fftn, "image"_a, "fftn(image) -> complex128, over all axes");
	m.def("ifftn", &ifftn, "spectrum"_a, "ifftn(spectrum) -> complex128");
	m.def("fftshift", &fftshift, "image"_a, "fftshift(image) -> same type, zero frequency to the middle");
	m.def("summed_area_table", &summedAreaTable, "image"_a, "summed_area_table(image) -> float64");
	m.def("rectangle_sum", &rectangleSum, "table"_a, "low"_a, "high"_a,
		"rectangle_sum(table, low, high) -> float. Sum from index low to high, both included, from a summed_area_table");

	m.def("histogram", &histogram, "image"_a, "bins"_a = 256, "histogram(image, bins=256) -> (counts, min, max)");
	m.def("joint_histogram", &jointHistogram, "a"_a, "b"_a, "bins_a"_a = 64, "bins_b"_a = 64,
		"joint_histogram(a, b, bins_a=64, bins_b=64) -> counts (bins_a, bins_b)");
	m.def("histogram_equalize", &histogramEqualize, "image"_a, "bins"_a = 256, "histogram_equalize(image, bins=256) -> same type");
	m.def("percentile", &percentileOf, "image"_a, "p"_a, "percentile(image, p) -> float, p from 0 to 100");
	m.def("polynomial_fit", &polynomialFit, "x"_a, "y"_a, "degree"_a = 1,
		"polynomial_fit(x, y, degree=1) -> (coefficients, lowest power first, residual std dev). degree 1 to 5");

	m.def("sample", &sample, "image"_a, "positions"_a, "method"_a = linear, border,
		"sample(image, positions, method='nearest'|'linear'|'quadratic'|'cubic', border='clamp') -> values. positions is (N, ndim), in index order");
	m.def("scatter_add", &scatterAdd, "image"_a, "positions"_a, "values"_a, "method"_a = linear, border,
		"scatter_add(image, positions, values, method='linear', border='clamp') -> copy with values spread in (sample's reverse)");
	m.def("sample_image", &sampleImage, "image"_a, "matrix"_a, "shape"_a = none, "method"_a = linear, "antialias"_a = true, border,
		"sample_image(image, matrix, shape=None, method='linear', antialias=True, border='clamp') -> float64. "
		"(ndim+1)x(ndim+1) homogeneous matrix in index order, mapping OUTPUT index to input position");

	m.def("lucas_kanade_flow", &lucasKanade, "frame0"_a, "frame1"_a, "window_radius"_a = 5, py::arg("border") = reflect,
		"lucas_kanade_flow(frame0, frame1, window_radius=5, border='reflect') -> flow, shape+(ndim,). [...,0] is x (LAST axis)");
	m.def("sift_flow", &siftFlow, "frame0"_a, "frame1"_a, "scales"_a = 5, "sigma0"_a = 1.6, "contrast"_a = 5.0, "cells"_a = 4,
		"ratio"_a = 0.8, "sift_flow(frame0, frame1, scales=5, sigma0=1.6, contrast=5, cells=4, ratio=0.8) -> (flow as lucas_kanade_flow, matches used)");
	m.def("detect_keypoints", &detectKeypoints, "image"_a, "scales"_a = 5, "sigma0"_a = 1.6, "contrast"_a = 5.0,
		"detect_keypoints(image, scales=5, sigma0=1.6, contrast=5) -> [{'position' (index order), 'scale', 'response'}]");
	m.def("compute_descriptors", &computeDescriptors, "image"_a, "keypoints"_a, "cells"_a = 4,
		"compute_descriptors(image, keypoints, cells=4) -> float64 (N, length)");
	m.def("match_descriptors", &matchDescriptors, "first"_a, "second"_a, "ratio"_a = 0.8,
		"match_descriptors(first, second, ratio=0.8) -> [(index0, index1, distance)]");

	m.def("flow_magnitude", &flowMagnitude, "flow"_a, "flow_magnitude(flow) -> float64, for flow of a 2D or 3D image");
	m.def("flow_to_color", &flowToColor, "flow"_a, "magnitude_cap"_a = -1.0,
		"flow_to_color(flow (H,W,2), magnitude_cap=-1) -> uint8 RGB (H,W,3)");
	m.def("flow_to_arrows", &flowToArrows, "flow"_a, "background"_a = none, "spacing"_a = 12,
		"color"_a = std::array<std::uint8_t, 3>{ 255, 255, 255 }, "magnitude_cap"_a = -1.0,
		"flow_to_arrows(flow (H,W,2), background=None, spacing=12, color=(255,255,255), magnitude_cap=-1) -> uint8 RGB (H,W,3)");
	m.def("bar_chart", &barChart, "values"_a, "width"_a = 256, "height"_a = 128, "bar_chart(values, width=256, height=128) -> uint8 picture");
	m.def("heatmap", &heatmap, "image"_a, "low"_a = 0.0, "high"_a = 100.0,
		"heatmap(image2d, low=0, high=100) -> uint8 gray, stretched between those percentiles");
	m.def("reduce_channels", &reduceChannels, "image"_a, "mode"_a,
		"reduce_channels(image, mode='sum'|'mean'|'max'|'magnitude'|'phase'|'rgb') -> float64, reducing the last axis");

	m.def("forward_project", &forwardProject, "volume"_a, "geometry"_a, "detector_shape"_a, "method"_a = linear,
		"antialias"_a = true, "step"_a = 1.0,
		"forward_project(volume, geometry, detector_shape, method='linear', antialias=True, step=1) -> sinogram, shape "
		"detector_shape+(views,). volume 2D or 3D; geometry (views, D, D+1), matrices over (x,y[,z]) = REVERSED index order");
	m.def("back_project", &backProject, "sinogram"_a, "geometry"_a, "volume_shape"_a, "method"_a = linear,
		"antialias"_a = true, "step"_a = 1.0,
		"back_project(sinogram, geometry, volume_shape, method='linear', antialias=True, step=1) -> volume (unfiltered)");
	m.def("max_density_bound", &maxDensityBound, "sinogram"_a, "geometry"_a, "volume_shape"_a, "step"_a = 1.0,
		"max_density_bound(sinogram, geometry, volume_shape, step=1) -> upper bound for each voxel");
	m.def("make_parallel_projection_matrix", &parallelMatrix, "rotation"_a, "translation"_a,
		"make_parallel_projection_matrix(rotation DxD, translation D-1) -> (D, D+1); the rotation's first D-1 rows are the detector axes");
	m.def("make_cone_beam_projection_matrix", &coneBeamMatrix, "source_position"_a, "rotation"_a, "focal_length"_a,
		"make_cone_beam_projection_matrix(source_position, rotation DxD, focal_length) -> (D, D+1); the rotation's last row is the viewing direction");

	// files: named with _ because they're for the app's own Open and Download, not for the list of operations
	m.def("_load_image", &loadImage);
	m.def("_load_nrrd", &loadNrrd);
	m.def("_load_dicom", &loadDicom);
	m.def("_save", &save);
	m.def("_load_video", &loadVideo, "path"_a, "width"_a = 0);
	m.def("_save_video", &saveVideo, "frames"_a, "path"_a, "fps"_a = 25);

	// every function above, by what it's for
	py::dict groups;
	groups["Visualize"] = py::make_tuple("heatmap", "flow_to_color", "flow_to_arrows", "flow_magnitude", "bar_chart",
		"reduce_channels", "to_displayable");
	groups["Filter"] = py::make_tuple("gaussian_blur", "box_blur", "median_filter", "percentile_filter", "convolve", "gradient",
		"histogram_equalize", "downsample");
	groups["Shapes and segmentation"] = py::make_tuple("threshold", "otsu_threshold", "two_means_threshold", "invert", "erode",
		"dilate", "morphological_open", "morphological_close", "distance_transform", "distance_transform_signed");
	groups["Frequency"] = py::make_tuple("fftn", "ifftn", "fftshift");
	groups["CT projection"] = py::make_tuple("make_parallel_projection_matrix", "make_cone_beam_projection_matrix",
		"forward_project", "back_project", "max_density_bound");
	groups["Motion and keypoints"] = py::make_tuple("lucas_kanade_flow", "sift_flow", "detect_keypoints", "compute_descriptors",
		"match_descriptors");
	groups["Resample and transform"] = py::make_tuple("sample", "scatter_add", "sample_image");
	groups["Measure"] = py::make_tuple("histogram", "joint_histogram", "percentile", "polynomial_fit", "summed_area_table",
		"rectangle_sum");
	m.attr("groups") = groups;
}
