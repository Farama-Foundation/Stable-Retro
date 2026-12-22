#pragma once

#include "memory.h"
#include "utils.h"

#include <cstddef>
#include <cstdint>
#include <deque>
#include <functional>
#include <vector>

namespace Retro {

struct Variable;
struct SearchResult {
	size_t address;
	uint64_t mult;
	uint64_t div;
	int64_t bias;

	bool operator<(const SearchResult&) const;
	bool operator==(const SearchResult&) const;
	bool operator!=(const SearchResult&) const;
};

struct TypedSearchResult : public SearchResult {
	TypedSearchResult(SearchResult&&, DataType&& type);
	TypedSearchResult(const SearchResult&, const DataType& type);
	TypedSearchResult(const TypedSearchResult&) = default;
	DataType type;

	bool operator==(const TypedSearchResult&) const;
	operator Variable() const;
};

class Search {
public:
	Search();
	Search(const std::vector<DataType>& types);
	void search(const AddressSpace& mem, int64_t value);
	void delta(const AddressSpace& mem, const AddressSpace& oldMem, Operation op, int64_t reference);

	// Explicit exports expand the full search. Use resultAt for paged access.
	std::vector<SearchResult> results() const;
	std::vector<TypedSearchResult> typedResults() const;
	TypedSearchResult resultAt(size_t row) const;
	void forEachResult(const std::function<void(const TypedSearchResult&)>& visit) const;
	std::vector<DataType> validTypes() const;

	void stuff(const std::vector<TypedSearchResult>&);
	void remove(const std::vector<TypedSearchResult>&);

	size_t numResults() const;

	bool hasUniqueResult() const;
	TypedSearchResult uniqueResult() const;

	Search& operator=(const Search&);

private:
	// Adjacent addresses sharing the same conversion and matching types form
	// one run. endRow is the cumulative number of typed rows through this run.
	struct Run {
		size_t address;
		size_t endRow;
		uint64_t mask;
		size_t conversion;
		size_t firstType;
	};

	struct Matches {
		std::vector<SearchResult> conversions;
		std::deque<Run> runs;

		size_t count() const;
		size_t length(size_t index) const;
		bool seed(size_t& cursor, size_t address, size_t count, const std::vector<SearchResult>& keys, size_t bands, std::vector<uint64_t>& masks) const;
		void append(size_t address, size_t conversion, size_t firstType, uint64_t mask);
	};

	void scan(const AddressSpace&, const AddressSpace* previous, Operation op, int64_t value);

	Matches m_current;
	std::vector<DataType> m_types;
	std::vector<bool> m_active;
	bool m_hasStarted = false;
};
}

namespace std {

template<>
struct hash<Retro::SearchResult> {
	size_t operator()(const Retro::SearchResult&) const;
};

template<>
struct hash<Retro::TypedSearchResult> {
	size_t operator()(const Retro::TypedSearchResult&) const;
};
}
