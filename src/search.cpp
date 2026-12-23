#ifndef NOMINMAX
#define NOMINMAX
#endif

#include "search.h"

#include <algorithm>
#include <array>
#include <bitset>
#include <cstring>
#include <map>
#include <stdexcept>
#include <tuple>
#include <unordered_set>
#include <utility>

using namespace Retro;
using namespace std;

vector<DataType> s_defaultTypes{
	">d8", ">n8",
	">d6", ">n6",
	"<u4", ">u4", "><u4", "<>u4", ">=u4", "<=u4", "=u4",
	"<i4", ">i4", "><i4", "<>i4", ">=i4", "<=i4", "=i4",
	"<d4", ">d4", "><d4", "<>d4", ">=d4", "<=d4", "=d4",
	"<n4", ">n4", "><n4", "<>n4", ">=n4", "<=n4", "=n4",
	"<u2", ">u2", "=u2",
	"<i2", ">i2", "=i2",
	"<d2", ">d2", "=d2",
	"|u1", "|i1", "|d1"
};

bool SearchResult::operator<(const SearchResult& other) const {
	if (address < other.address) {
		return true;
	}
	if (address > other.address) {
		return false;
	}
	if (mult < other.mult) {
		return true;
	}
	if (mult > other.mult) {
		return false;
	}
	if (div < other.div) {
		return true;
	}
	if (div > other.div) {
		return false;
	}
	if (bias < other.bias) {
		return true;
	}
	return false;
}

bool SearchResult::operator==(const SearchResult& other) const {
	if (address != other.address) {
		return false;
	}
	if (mult != other.mult) {
		return false;
	}
	if (div != other.div) {
		return false;
	}
	if (bias != other.bias) {
		return false;
	}
	return true;
}

bool SearchResult::operator!=(const SearchResult& other) const {
	return !(*this == other);
}

TypedSearchResult::TypedSearchResult(SearchResult&& result, DataType&& type)
	: SearchResult(result)
	, type(type) {
}

TypedSearchResult::TypedSearchResult(const SearchResult& result, const DataType& type)
	: SearchResult(result)
	, type(type) {
}

bool TypedSearchResult::operator==(const TypedSearchResult& other) const {
	return *static_cast<const SearchResult*>(this) == static_cast<const SearchResult&>(other) && type == other.type;
}

TypedSearchResult::operator Variable() const {
	return Variable{ type, address };
}

namespace {
constexpr size_t chunkSize = 4096;
constexpr size_t maskBits = 64;

size_t bitCount(uint64_t mask) {
	return bitset<maskBits>(mask).count();
}

size_t firstBit(uint64_t mask) {
	// Isolate the lowest set bit. Counting the bits below it is portable C++14.
	return bitCount((mask & -mask) - 1);
}

// Several byte encodings can identify the same conversion. Merge their
// candidate addresses before decoding, as the old sort/unique pass did.
using Needles = map<SearchResult, vector<int64_t>>;

Needles searchValues(int64_t value) {
	Needles values;
	auto add = [&](int64_t encoded, uint64_t mult = 1, uint64_t div = 1, int64_t bias = 0) {
		values[{ 0, mult, div, bias }].push_back(encoded);
	};
	add(value);
	uint64_t scale = 1;
	for (int64_t v = value; v && !(v % 10);) {
		v /= 10;
		scale *= 10;
		add(v, 1, scale);
	}
	scale = 1;
	for (int64_t v = value; v && !(v & 0xF);) {
		v >>= 4;
		scale <<= 4;
		add(v, 1, scale);
	}
	scale = 1;
	for (int64_t v = value; v && v < 0x100000000 && scale < 4;) {
		v = static_cast<uint64_t>(v) << 1;
		scale <<= 1;
		add(v, scale);
	}
	add(static_cast<uint64_t>(value) + 1, 1, 1, 1);
	add(static_cast<uint64_t>(value) - 1, 1, 1, -1);

	auto addDecimal = [&](int64_t encoded, unsigned shift) {
		if (encoded == value) {
			return;
		}
		add(encoded);
		uint64_t divisor = 1;
		while (encoded && !(encoded & 0xF)) {
			encoded >>= shift;
			divisor <<= shift;
			add(encoded, 1, divisor);
		}
	};
	addDecimal(toBcd(value), 4);
	addDecimal(toLNBcd(value), 8);
	return values;
}

// Keep the byte prefilter separate from decoding. A numeric comparison
// alone would accept extra scaled, BCD and zero-padded representations.
void markCandidates(const uint8_t* logical, size_t count, size_t size, int64_t value, const array<bool, 256>& present, uint8_t* matches) {
	uint64_t encoded = value;
	if (value < 0) {
		if (value > -0x100) {
			encoded &= 0xFF;
		} else if (value > -0x10000) {
			encoded &= 0xFFFF;
		} else if (value > -0x100000000) {
			encoded &= 0xFFFFFFFF;
		}
	}

	// Match every byte in the same logical order used by the type decoder.
	// The window includes up to eight bytes of lookahead beyond count.
	uint8_t starts[chunkSize + 8];
	uint8_t ends[chunkSize + 8];
	size_t width = 0;
	bool started = false;
	do {
		uint8_t byte = encoded;
		encoded >>= 8;
		++width;
		if (!started) {
			// The initial byte search falls back to the next byte only if
			// there were no hits anywhere in the address space.
			if (!present[byte]) {
				continue;
			}
			for (size_t i = 0; i < size; ++i) {
				starts[i] = ends[i] = logical[i] == byte;
			}
			started = true;
		} else {
			for (size_t i = 0; i + 1 < size; ++i) {
				starts[i] |= starts[i + 1] && logical[i] == byte;
			}
			for (size_t i = size - 1; i > 0; --i) {
				ends[i] |= ends[i - 1] && logical[i] == byte;
			}
		}
	} while (encoded);
	if (!started) {
		return;
	}
	for (size_t i = 0; i < count; ++i) {
		if (starts[i] && i + width <= size && ends[i + width - 1]) {
			matches[i] = 1;
		}
		// Also consider leading zero bytes up to a four-byte value.
		for (size_t j = 1; width + j <= 4 && i + j < size && !logical[i + j - 1]; ++j) {
			matches[i] |= starts[i + j];
		}
	}
}
}

Search::Search()
	: Search(s_defaultTypes) {
}

Search::Search(const vector<DataType>& types)
	: m_types(types)
	, m_active(types.size(), true) {
}

size_t Search::Matches::count() const {
	return runs.empty() ? 0 : runs.back().endRow;
}

size_t Search::Matches::length(size_t index) const {
	const auto& run = runs[index];
	return (run.endRow - (index ? runs[index - 1].endRow : 0)) / patterns[run.pattern].width;
}

bool Search::Column::operator==(const Column& other) const {
	return conversion == other.conversion && firstType == other.firstType && mask == other.mask;
}

bool Search::Column::operator<(const Column& other) const {
	return tie(conversion, firstType, mask) < tie(other.conversion, other.firstType, other.mask);
}

// Collect a complete address before deciding whether to extend the last run.
// Only the builder needs the lookup table for patterns shared by disjoint runs.
struct Search::Builder {
	Matches& output;
	vector<Column> columns;
	map<vector<Column>, size_t> indices;

	explicit Builder(Matches& output)
		: output(output) {
	}

	void addType(size_t conversion, size_t index) {
		const size_t firstType = index / maskBits * maskBits;
		const uint64_t bit = uint64_t(1) << (index % maskBits);
		if (!columns.empty()) {
			auto& last = columns.back();
			// Masks expand from low to high bits. Start a new column if
			// combining these rows would change the saved order.
			if (last.conversion == conversion && last.firstType == firstType && last.mask < bit) {
				last.mask |= bit;
				return;
			}
		}
		columns.push_back({ conversion, firstType, bit });
	}

	void append(size_t address) {
		if (columns.empty()) {
			return;
		}
		auto& runs = output.runs;
		auto& patterns = output.patterns;
		if (!runs.empty()) {
			auto& last = runs.back();
			const auto& pattern = patterns[last.pattern];
			if (columns == pattern.columns && address - last.address == output.length(runs.size() - 1)) {
				last.endRow += pattern.width;
				columns.clear();
				return;
			}
		}
		auto it = indices.lower_bound(columns);
		if (it == indices.end() || it->first != columns) {
			size_t width = 0;
			for (const auto& column : columns) {
				width += bitCount(column.mask);
			}
			it = indices.emplace_hint(it, columns, patterns.size());
			patterns.push_back({ columns, width });
		}
		const size_t index = it->second;
		runs.push_back({ address, output.count() + patterns[index].width, index });
		columns.clear();
	}
};

void Search::search(const AddressSpace& mem, int64_t value) {
	scan(mem, nullptr, Operation::EQUAL, value);
}

void Search::delta(const AddressSpace& mem, const AddressSpace& oldMem, Operation op, int64_t reference) {
	scan(mem, &oldMem, op, reference);
}

// Restore only the previously matched types for this address window.
// Runs spanning more than one chunk stay at the cursor for the next pass.
bool Search::Matches::seed(size_t& cursor, size_t address, size_t count, const vector<SearchResult>& keys, size_t bands, vector<uint64_t>& masks) const {
	if (cursor == runs.size() || runs[cursor].address >= address + count) {
		return false;
	}
	fill(masks.begin(), masks.end(), 0);
	bool any = false;
	for (; cursor < runs.size(); ++cursor) {
		const Run& run = runs[cursor];
		if (run.address >= address + count) {
			break;
		}
		size_t stop = run.address + length(cursor);
		if (stop <= address) {
			continue;
		}
		for (const auto& column : patterns[run.pattern].columns) {
			const auto& key = conversions[column.conversion];
			auto found = lower_bound(keys.begin(), keys.end(), key);
			if (found == keys.end() || *found != key) {
				continue;
			}
			size_t index = (found - keys.begin()) * bands + column.firstType / maskBits;
			auto out = masks.begin() + index * chunkSize;
			for (size_t i = max(run.address, address); i < min(stop, address + count); ++i) {
				out[i - address] |= column.mask;
			}
			any = true;
		}
		if (stop > address + count) {
			break;
		}
	}
	return any;
}

namespace {
// Decode the overlay once per chunk, including the bytes needed for
// multi-byte values starting at the last address in the chunk.
struct Window {
	const uint8_t* bytes;
	uint8_t buffer[chunkSize + 16];

	Window(const MemoryView<>& block, size_t offset, size_t span, const MemoryOverlay& overlay)
		: bytes(static_cast<const uint8_t*>(block.offset(offset))) {
		if (overlay.width > 1 && span) {
			// Overlay decoding reads whole words. Never read beyond the
			// backing block if the final word is incomplete.
			size_t whole = span - span % overlay.width;
			overlay.parse(block.offset(0), offset, buffer, whole);
			memcpy(buffer + whole, bytes + whole, span - whole);
			bytes = buffer;
		}
	}
};

struct Filter {
	const vector<DataType>& types;
	const uint8_t* current;
	const uint8_t* prior;
	size_t size;
	int64_t value;
	Operation op;

	// A null candidate array denotes a delta search. Identical chunks
	// have already been checked against the requested delta operation.
	void apply(uint64_t* masks, size_t firstType, size_t count, const SearchResult& key, const uint8_t* candidates) const {
		static const DataType bcd("=d8");
		const uint64_t bcdMult = bcd.decode(&key.mult);
		const uint64_t bcdDiv = bcd.decode(&key.div);
		const bool validBcd = isBcd(key.mult) && isBcd(key.div) && bcdMult;
		const size_t width = min(maskBits, types.size() - firstType);
		const uint64_t valid = UINT64_MAX >> (maskBits - width);
		for (size_t i = 0; i < count; ++i) {
			if (candidates && !candidates[i]) {
				masks[i] = 0;
				continue;
			}
			masks[i] &= valid;
			if (!candidates && !prior && i + 8 <= size) {
				continue;
			}
			for (uint64_t bits = masks[i]; bits; bits &= bits - 1) {
				const auto& type = types[firstType + firstBit(bits)];
				bool match = i + type.width <= size;
				if (match && candidates) {
					const bool packed = type.repr == Repr::BCD;
					const uint64_t mult = packed ? bcdMult : key.mult;
					const uint64_t div = packed ? bcdDiv : key.div;
					match = (!packed || validBcd) && static_cast<int64_t>(type.decode(current + i) / mult * div - key.bias) == value;
				} else if (match && prior) {
					uint64_t delta = static_cast<uint64_t>(type.decode(current + i)) - type.decode(prior + i);
					match = calculate(op, value, static_cast<int64_t>(delta));
				}
				if (!match) {
					masks[i] &= ~(bits & -bits);
				}
			}
		}
	}
};
}

void Search::scan(const AddressSpace& mem, const AddressSpace* previous, Operation op, int64_t value) {
	if (m_hasStarted && !numResults()) {
		if (previous) {
			m_active.assign(m_types.size(), false);
		}
		return;
	}
	Needles values;
	array<bool, 256> present{};
	if (previous) {
		values[{ 0, 1, 1, 0 }] = {};
	} else {
		values = searchValues(value);
		// Byte order changes positions but leaves the set of bytes unchanged.
		for (const auto& block : mem.blocks()) {
			for (size_t i = 0; i < block.second.size(); ++i) {
				present[block.second[i]] = true;
			}
		}
	}

	Matches next;
	Builder builder(next);
	for (const auto& entry : values) {
		next.conversions.push_back(entry.first);
	}
	// Each column covers one conversion and up to 64 configured types.
	// Allocate only one chunk of these columns, even on refinements.
	const size_t bands = (m_types.size() + maskBits - 1) / maskBits;
	const size_t columns = values.size() * bands;
	vector<uint64_t> masks(columns * chunkSize);
	vector<uint64_t> active(bands);
	size_t cursor = 0;
	for (const auto& entry : mem.blocks()) {
		const auto& block = entry.second;
		const auto& before = previous ? previous->block(entry.first) : block;
		const size_t size = min(block.size(), before.size());
		for (size_t begin = 0; begin < size; begin += chunkSize) {
			const size_t count = min(size - begin, chunkSize);
			const size_t address = entry.first + begin;
			if (!m_hasStarted) {
				fill(masks.begin(), masks.end(), UINT64_MAX);
			} else if (!m_current.seed(cursor, address, count, next.conversions, bands, masks)) {
				continue;
			}

			const size_t span = min(size - begin, count + 8);
			const bool unchanged = previous && !memcmp(block.offset(begin), before.offset(begin), span);
			if (unchanged && !calculate(op, value, 0)) {
				continue;
			}
			const Window current(block, begin, span, mem.overlay());
			const Window prior(before, begin, previous && !unchanged ? span : 0, mem.overlay());
			const Filter filter{ m_types, current.bytes, previous && !unchanged ? prior.bytes : nullptr, span, value, op };
			size_t column = 0;
			for (const auto& needle : values) {
				uint8_t candidates[chunkSize]{};
				for (int64_t encoded : needle.second) {
					markCandidates(current.bytes, count, span, encoded, present, candidates);
				}
				for (size_t band = 0; band < bands; ++band) {
					filter.apply(&masks[column * chunkSize], band * maskBits, count, needle.first, previous ? nullptr : candidates);
					++column;
				}
			}
			// Preserve the original address, conversion and type order.
			for (size_t i = 0; i < count; ++i) {
				for (size_t c = 0; c < columns; ++c) {
					const auto mask = masks[c * chunkSize + i];
					if (mask) {
						active[c % bands] |= mask;
						builder.columns.push_back({ c / bands, (c % bands) * maskBits, mask });
					}
				}
				builder.append(address + i);
			}
		}
	}
	if (previous) {
		for (size_t t = 0; t < m_types.size(); ++t) {
			m_active[t] = active[t / maskBits] & (uint64_t(1) << (t % maskBits));
		}
	}
	m_current = move(next);
	m_hasStarted = true;
}

size_t Search::numResults() const {
	return m_current.count();
}

TypedSearchResult Search::resultAt(size_t row) const {
	const auto& runs = m_current.runs;
	auto it = upper_bound(runs.begin(), runs.end(), row, [](size_t index, const Run& run) {
		return index < run.endRow;
	});
	if (it == runs.end()) {
		throw out_of_range("Search result index");
	}
	if (it != runs.begin()) {
		row -= (it - 1)->endRow;
	}
	const auto& pattern = m_current.patterns[it->pattern];
	const size_t address = it->address + row / pattern.width;
	row %= pattern.width;
	for (const auto& column : pattern.columns) {
		const size_t width = bitCount(column.mask);
		if (row >= width) {
			row -= width;
			continue;
		}
		auto key = m_current.conversions[column.conversion];
		key.address = address;
		uint64_t bits = column.mask;
		for (; row; --row) {
			bits &= bits - 1;
		}
		return TypedSearchResult(key, m_types[column.firstType + firstBit(bits)]);
	}
	throw logic_error("Invalid search pattern width");
}

template<typename F>
void Search::Matches::forEachAddress(F visit) const {
	for (size_t i = 0; i < runs.size(); ++i) {
		const Run& run = runs[i];
		const size_t count = length(i);
		for (size_t j = 0; j < count; ++j) {
			visit(run.address + j, patterns[run.pattern]);
		}
	}
}

void Search::forEachResult(const function<void(const TypedSearchResult&)>& visit) const {
	m_current.forEachAddress([&](size_t address, const Pattern& pattern) {
		for (const auto& column : pattern.columns) {
			auto key = m_current.conversions[column.conversion];
			key.address = address;
			for (uint64_t bits = column.mask; bits; bits &= bits - 1) {
				visit(TypedSearchResult(key, m_types[column.firstType + firstBit(bits)]));
			}
		}
	});
}

vector<SearchResult> Search::results() const {
	vector<SearchResult> results;
	m_current.forEachAddress([&](size_t address, const Pattern& pattern) {
		for (const auto& column : pattern.columns) {
			auto key = m_current.conversions[column.conversion];
			key.address = address;
			if (results.empty() || results.back() != key) {
				results.push_back(key);
			}
		}
	});
	return results;
}

vector<TypedSearchResult> Search::typedResults() const {
	vector<TypedSearchResult> results;
	results.reserve(numResults());
	forEachResult([&](const TypedSearchResult& result) {
		results.emplace_back(result);
	});
	return results;
}

vector<DataType> Search::validTypes() const {
	vector<DataType> types;
	for (size_t i = 0; i < m_types.size(); ++i) {
		if (m_active[i]) {
			types.emplace_back(m_types[i]);
		}
	}
	return types;
}

void Search::stuff(const vector<TypedSearchResult>& results) {
	Matches next;
	Builder builder(next);
	vector<bool> used;
	auto row = results.begin();
	while (row != results.end()) {
		const SearchResult& group = *row;
		SearchResult key = group;
		key.address = 0;
		auto& keys = next.conversions;
		auto it = find(keys.begin(), keys.end(), key);
		size_t conversion = it - keys.begin();
		if (it == keys.end()) {
			keys.push_back(key);
		}

		// The saved rows identify types by value. Each occurrence within an
		// address and conversion must consume a separate configured slot.
		used.assign(m_types.size(), false);
		size_t firstUnused = 0;
		do {
			size_t index = firstUnused;
			while (index < m_types.size() && (used[index] || m_types[index] != row->type)) {
				++index;
			}
			if (index == m_types.size()) {
				m_types.push_back(row->type);
				m_active.push_back(true);
				used.push_back(false);
			}
			used[index] = true;
			if (index == firstUnused) {
				++firstUnused;
			}

			builder.addType(conversion, index);
			++row;
		} while (row != results.end() && group == *row);
		if (row == results.end() || row->address != group.address) {
			builder.append(group.address);
		}
	}
	m_current = move(next);
	m_hasStarted = true;
}

void Search::remove(const vector<TypedSearchResult>& removedResults) {
	unordered_set<TypedSearchResult> removed(removedResults.begin(), removedResults.end());
	Matches next;
	Builder builder(next);
	next.conversions = m_current.conversions;
	m_current.forEachAddress([&](size_t address, const Pattern& pattern) {
		for (auto column : pattern.columns) {
			auto key = m_current.conversions[column.conversion];
			key.address = address;
			for (uint64_t bits = column.mask; bits; bits &= bits - 1) {
				size_t type = firstBit(bits);
				if (removed.count(TypedSearchResult(key, m_types[column.firstType + type]))) {
					column.mask &= ~(uint64_t(1) << type);
				}
			}
			if (column.mask) {
				builder.columns.push_back(column);
			}
		}
		builder.append(address);
	});
	m_current = move(next);
}

bool Search::hasUniqueResult() const {
	if (!numResults()) {
		return false;
	}
	const auto first = resultAt(0);
	for (size_t i = 1; i < numResults(); ++i) {
		const auto result = resultAt(i);
		if (static_cast<const SearchResult&>(first) != result && first.address + first.type.width != result.address + result.type.width) {
			return false;
		}
	}
	return true;
}

TypedSearchResult Search::uniqueResult() const {
	return resultAt(0);
}

Search& Search::operator=(const Search& other) {
	if (this != &other) {
		m_current = other.m_current;
		m_types = vector<DataType>(other.m_types);
		m_active = other.m_active;
		m_hasStarted = other.m_hasStarted;
	}
	return *this;
}

// From CityHash
#if __SIZEOF_SIZE_T__ == 8
template<class T>
inline void hash_combine(std::size_t& seed, const T& v) {
	std::hash<T> hasher;
	const std::size_t kMul = 0x9ddfea08eb382d69ULL;
	std::size_t a = (hasher(v) ^ seed) * kMul;
	a ^= (a >> 47);
	std::size_t b = (seed ^ a) * kMul;
	b ^= (b >> 47);
	seed = b * kMul;
}
#elif __SIZEOF_SIZE_T__ == 4
inline void hash_combine(std::size_t& seed, const T& v) {
	std::hash<T> hasher;
	const std::size_t kMul = 0x9e3779b9;
	std::size_t a = (hasher(v) ^ seed) * kMul;
	a ^= (a >> 47);
	std::size_t b = (seed ^ a) * kMul;
	b ^= (b >> 47);
	seed = b * kMul;
}
#else
#error Unsupported __SIZEOF_SIZE_T__
#endif

size_t hash<SearchResult>::operator()(const SearchResult& result) const {
	size_t seed = 0;
	hash_combine(seed, hash<size_t>()(result.address));
	hash_combine(seed, hash<uint64_t>()(result.mult));
	hash_combine(seed, hash<uint64_t>()(result.div));
	hash_combine(seed, hash<int64_t>()(result.bias));
	return seed;
}

size_t hash<TypedSearchResult>::operator()(const TypedSearchResult& result) const {
	size_t seed = 0;
	hash_combine(seed, hash<SearchResult>()(result));
	hash_combine(seed, hash<DataType>()(result.type));
	return seed;
}
