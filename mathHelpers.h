#pragma once
#include <array>
#include <cmath>
#include <limits> // nan
#include <vector>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

namespace ndl
{
	static constexpr double _pow(double x, int y) { return y == 0 ? 1.0 : x * _pow(x, y - 1); }
	static constexpr int _factorial(int x) { return x == 0 ? 1 : x * _factorial(x - 1); }
	static constexpr double _exp(double x) { return 1.0 + x + _pow(x, 2) / _factorial(2) + _pow(x, 3) / _factorial(3) + _pow(x, 4) / _factorial(4) + _pow(x, 5) / _factorial(5) + _pow(x, 6) / _factorial(6) + _pow(x, 7) / _factorial(7) + _pow(x, 8) / _factorial(8) + _pow(x, 9) / _factorial(9); }
	static constexpr double _gaussian(double sigma, double position) { return (double)_exp(-((position * position) / (2 * sigma * sigma))); }
	static constexpr int _ceil(double num) { return (static_cast<double>(static_cast<int>(num)) == num) ? static_cast<int>(num) : static_cast<int>(num) + ((num > 0) ? 1 : 0); }
	static constexpr int _kernelSize(double sigma) { return (int)_ceil(3.0f * sigma); }
	static constexpr int _kernelRadius(double sigma) { return _kernelSize(sigma) / 2; }
	static constexpr int _swapx(int valuex, int valuey, int valuez, bool swapXY, bool swapYZ, bool swapZX) { return swapXY ? ((swapZX ? (valuez) : (valuey))) : (swapZX ? (valuez) : (valuex)); }
	static constexpr int _swapy(int valuex, int valuey, int valuez, bool swapXY, bool swapYZ, bool swapZX) { return swapXY ? (swapYZ ? (valuez) : (valuex)) : (swapYZ ? (valuez) : (valuey)); }
	static constexpr int _swapz(int valuex, int valuey, int valuez, bool swapXY, bool swapYZ, bool swapZX) { return swapYZ ? (swapZX ? (valuex) : (valuey)) : (swapZX ? (valuex) : (valuez)); }
	// Both fold any x into [0, M), however far out it is: a window can be wider than the image. M must be above 0.
	// _wrap tiles the image (period M); _reflect mirrors it, edges repeated (period 2M: 0..M-1, M-1..0).
	static constexpr int _wrap(int M, int x) { return (x % M < 0) ? (x % M + M) : (x % M); }
	static constexpr int _reflect(int M, int x) { return (_wrap(2 * M, x) < M) ? _wrap(2 * M, x) : (2 * M - 1 - _wrap(2 * M, x)); }
	static constexpr int _clamp(int M, int x) { return (x < 0) ? 0 : ((x >= M) ? (M - 1) : x); }
	template <class T> static constexpr auto _abs(const T & value) -> T { return (T{} < value) ? value : -value; }
    template <class T> static constexpr int _sgn(T val) { return (T(0) < val) - (val < T(0)); }
}