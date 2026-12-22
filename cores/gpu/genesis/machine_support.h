#pragma once

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cmath>
#include <climits>

#ifdef __CUDACC__
#define MACHINE_HD __host__ __device__
#define MACHINE_NOINLINE __noinline__
#define MACHINE_FORCEINLINE __forceinline__
#else
#define MACHINE_HD
#define MACHINE_NOINLINE
#define MACHINE_FORCEINLINE inline
#endif

namespace genesis_machine {
struct Machine;

template<typename Result, typename... Args> struct Bound {
	Machine* owner;
	Result (Machine::*function)(Args...);

	MACHINE_HD Bound() = default;
	MACHINE_HD Bound(std::nullptr_t) : owner(nullptr), function(nullptr) {}
	MACHINE_HD Bound(Machine* object, Result (Machine::*method)(Args...))
	    : owner(object), function(method) {}
	MACHINE_HD explicit operator bool() const { return function != nullptr; }
	MACHINE_HD Bound& operator*() { return *this; }
	MACHINE_HD const Bound& operator*() const { return *this; }
	MACHINE_HD Result operator()(Args... args) const {
		return (owner->*function)(args...);
	}
	MACHINE_HD bool operator==(const Bound& other) const {
		return owner == other.owner && function == other.function;
	}
	MACHINE_HD bool operator!=(const Bound& other) const { return !(*this == other); }
};
}
