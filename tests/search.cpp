#include "gtest/gtest.h"
#include "gmock/gmock.h"

#include "search.h"

#include <map>
#include <memory>
#include <stdexcept>
#include <unordered_set>
#include <vector>

using namespace std;
using namespace ::testing;

namespace Retro {

std::ostream& operator<<(std::ostream& o, const SearchResult& result) {
	return o << "(" << result.address << ", " << result.mult << ", " << result.div << ", " << result.bias << ")";
}

std::ostream& operator<<(std::ostream& o, const TypedSearchResult& result) {
	return o << "(" << static_cast<const SearchResult&>(result) << ", " << result.type.type << ")";
}

TEST(Search, LargeUnchangedRam) {
	// Dreamcast RAM and type list. Expanding all these rows would take 26 GiB.
	const size_t base = 0xC000000;
	const size_t size = size_t{ 16 } * 1024 * 1024;
	vector<uint8_t> ram(size);
	AddressSpace mem;
	mem.addBlock(base, size, ram.data());
	AddressSpace before;
	before.clone(mem);
	const vector<DataType> types{ "|u1", "<u2", "<u4", "|i1", "<i2", "<i4", "|d1", "<d2", "<d4", "<d6", "<d8", "<n4", "<n6", "<n8" };
	Search search(types);
	search.delta(mem, before, Operation::ZERO, 0);
	size_t count = 0;
	for (const auto& type : types) {
		count += size - type.width + 1;
	}
	ASSERT_EQ(search.numResults(), count);
	EXPECT_FALSE(search.hasUniqueResult());
	EXPECT_EQ(search.resultAt(0).address, base);
	EXPECT_EQ(search.resultAt(4096 * types.size() + 2).type, types[2]);
	EXPECT_EQ(search.resultAt(4096 * types.size() + 2).address, base + 4096);
	EXPECT_EQ(search.resultAt(count - 1).address, base + size - 1);
	EXPECT_EQ(search.resultAt(count - 1).type, DataType("|d1"));
	EXPECT_THROW(search.resultAt(count), out_of_range);

	// The change is in the next chunk, but also affects wider values in this one.
	ram[4096] = 1;
	search.delta(mem, before, Operation::NONZERO, 0);
	ASSERT_GT(search.numResults(), 0u);
	EXPECT_EQ(search.resultAt(0).address, base + 4096 - 7);
	EXPECT_EQ(search.resultAt(search.numResults() - 1).address, base + 4096);
	before.clone(mem);
	search.delta(mem, before, Operation::NONZERO, 0);
	EXPECT_EQ(search.numResults(), 0u);
	search.search(mem, 0);
	EXPECT_EQ(search.numResults(), 0u);
}

TEST(Search, AbsoluteAcrossChunkAndBlockBoundaries) {
	vector<uint8_t> ram(4100, 99);
	ram[4095] = 0x12;
	ram[4096] = 0x34;
	ram.back() = 0x12;
	uint8_t other[] = { 0x34, 0x12, 0x34 };
	AddressSpace mem;
	mem.addBlock(7, ram.size(), ram.data());
	mem.addBlock(10000, sizeof(other), other);
	Search search(vector<DataType>{ ">u2" });
	search.search(mem, 0x1234);
	ASSERT_EQ(search.numResults(), 2u);
	EXPECT_EQ(search.resultAt(0).address, 7u + 4095);
	EXPECT_EQ(search.resultAt(1).address, 10001u);

	ram[4096] = 0x35;
	search.search(mem, 0x1235);
	ASSERT_TRUE(search.hasUniqueResult());
	EXPECT_EQ(search.uniqueResult().address, 7u + 4095);
}

TEST(Search, AbsoluteWithWordOverlay) {
	vector<uint8_t> ram(4100, 99);
	AddressSpace mem;
	mem.setOverlay(MemoryOverlay('=', '>', 2));
	mem.addBlock(0, ram.size(), ram.data());
	mem[Variable("|u1", 0)] = 42;
	mem[Variable(">u2", 4095)] = 0x1234;
	mem[Variable(">u2", 4098)] = 0x1234;

	Search bytes(vector<DataType>{ "|u1" });
	bytes.search(mem, 42);
	ASSERT_EQ(bytes.numResults(), 1u);
	EXPECT_EQ(bytes.resultAt(0).address, 0u);

	Search words(vector<DataType>{ ">u2" });
	words.search(mem, 0x1234);
	ASSERT_EQ(words.numResults(), 2u);
	EXPECT_EQ(words.resultAt(0).address, 4095u);
	EXPECT_EQ(words.resultAt(1).address, 4098u);

	mem[Variable(">u2", 4095)] = 0x1236;
	words.search(mem, 0x1236);
	ASSERT_EQ(words.numResults(), 1u);
	EXPECT_EQ(words.resultAt(0).address, 4095u);
}

TEST(Search, OverlayAcrossChunks) {
	vector<uint8_t> ram(4100, 99);
	AddressSpace mem;
	mem.setOverlay(MemoryOverlay('=', '>', 2));
	mem.addBlock(0, ram.size(), ram.data());
	mem[Variable(">u2", 4095)] = 0x1234;
	Search search(vector<DataType>{ ">u2" });
	search.delta(mem, mem, Operation::ZERO, 0);
	AddressSpace before;
	before.clone(mem);
	mem[Variable(">u2", 4095)] = 0x1235;
	search.delta(mem, before, Operation::EQUAL, 1);
	ASSERT_EQ(search.numResults(), 1u);
	EXPECT_EQ(search.resultAt(0).address, 4095u);
}

TEST(Search, TypeMasksAndConversionOrder) {
	vector<DataType> types(64, DataType("|i1"));
	types.emplace_back("|u1");
	uint8_t ram[] = { 1, 1, 1 };
	AddressSpace mem;
	mem.addBlock(0, sizeof(ram), ram);
	Search search(types);
	search.search(mem, 1);
	ASSERT_EQ(search.numResults(), 195u);
	EXPECT_EQ(search.resultAt(64).type, DataType("|u1"));
	EXPECT_EQ(search.resultAt(65).address, 1u);
	search.search(mem, 1);
	EXPECT_EQ(search.numResults(), 195u);

	Search scaled(vector<DataType>{ "|u1", "|d1" });
	scaled.search(mem, 10);
	ASSERT_EQ(scaled.numResults(), 6u);
	EXPECT_EQ(scaled.resultAt(0).div, 10u);
	EXPECT_EQ(scaled.resultAt(1).div, 16u);
	EXPECT_EQ(scaled.resultAt(2).address, 1u);
	scaled.search(mem, 10);
	EXPECT_EQ(scaled.numResults(), 6u);
	scaled.delta(mem, mem, Operation::ZERO, 0);
	EXPECT_EQ(scaled.numResults(), 0u);
}

TEST(Search, RepeatedConversions) {
	// Both conversions repeat across chunk boundaries. Keep the rows in
	// address order even when a removal splits the run at a page boundary.
	vector<uint8_t> ram(8200, 1);
	AddressSpace mem;
	mem.addBlock(7, ram.size(), ram.data());
	Search search(vector<DataType>{ "|u1", "|d1" });
	search.search(mem, 10);
	ASSERT_EQ(search.numResults(), 2 * ram.size());
	ASSERT_EQ(search.m_current.runs.size(), 1u);
	EXPECT_EQ(search.m_current.patterns.front().columns.size(), 2u);
	const auto rows = search.typedResults();
	const auto keys = search.results();
	ASSERT_EQ(keys.size(), rows.size());
	for (size_t i = 0; i < rows.size(); ++i) {
		EXPECT_EQ(keys[i].address, 7 + i / 2);
		EXPECT_EQ(keys[i].div, i % 2 ? 16u : 10u);
		EXPECT_EQ(keys[i], static_cast<const SearchResult&>(rows[i]));
		EXPECT_EQ(search.resultAt(i), rows[i]);
	}

	Search restored(search.validTypes());
	restored.stuff(rows);
	ASSERT_EQ(restored.m_current.runs.size(), 1u);
	restored.search(mem, 10);
	EXPECT_EQ(restored.typedResults(), rows);
	ASSERT_EQ(restored.m_current.runs.size(), 1u);

	restored.remove({ rows[8192] });
	ASSERT_EQ(restored.m_current.runs.size(), 3u);
	EXPECT_EQ(restored.m_current.patterns.size(), 2u);
	restored.search(mem, 10);
	ASSERT_EQ(restored.numResults(), rows.size() - 1);
	EXPECT_EQ(restored.resultAt(8191), rows[8191]);
	EXPECT_EQ(restored.resultAt(8192), rows[8193]);
	EXPECT_EQ(restored.resultAt(8193), rows[8194]);
	EXPECT_EQ(restored.resultAt(restored.numResults() - 1), rows.back());
}

TEST(Search, RestoreRepeatedTypes) {
	vector<DataType> types(64, DataType("|i1"));
	types.emplace_back("|u1");
	uint8_t ram[] = { 1, 1, 1 };
	AddressSpace mem;
	mem.addBlock(0, sizeof(ram), ram);
	Search original(types);
	original.search(mem, 1);
	const auto rows = original.typedResults();
	ASSERT_EQ(rows.size(), 195u);

	Search restored(original.validTypes());
	restored.stuff(rows);
	ASSERT_EQ(restored.m_current.runs.size(), 1u);
	EXPECT_EQ(restored.m_current.patterns.front().columns.size(), 2u);
	EXPECT_EQ(restored.typedResults(), rows);
	EXPECT_EQ(restored.results(), original.results());
	restored.search(mem, 1);
	ASSERT_EQ(restored.typedResults(), rows);
	restored.delta(mem, mem, Operation::ZERO, 0);
	EXPECT_EQ(restored.typedResults(), rows);
	EXPECT_EQ(restored.validTypes(), types);
}

TEST(Search, RestoreTypeOrder) {
	// A caller can restore rows using a different order of configured types.
	// Preserve the supplied order until the next scan.
	Search restored(vector<DataType>{ "|i1", "|u1", "|u1" });
	const SearchResult key{ 0, 1, 1, 0 };
	const vector<TypedSearchResult> rows{ { key, "|u1" }, { key, "|i1" }, { key, "|u1" } };
	restored.stuff(rows);
	ASSERT_EQ(restored.typedResults(), rows);
	uint8_t ram[] = { 1 };
	AddressSpace mem;
	mem.addBlock(0, sizeof(ram), ram);
	restored.search(mem, 1);
	ASSERT_EQ(restored.numResults(), 3u);
	EXPECT_EQ(restored.resultAt(0), rows[1]);
	EXPECT_EQ(restored.resultAt(1), rows[0]);
	EXPECT_EQ(restored.resultAt(2), rows[2]);
}

TEST(Search, CopyRemoveAndRestore) {
	uint8_t ram[12]{};
	AddressSpace mem;
	mem.addBlock(0, sizeof(ram), ram);
	Search search(vector<DataType>{ "|u1", "|d1" });
	search.search(mem, 0);
	ASSERT_EQ(search.numResults(), 24u);
	Search copy;
	copy = search;
	copy.remove({ search.resultAt(8), search.resultAt(13) });
	EXPECT_EQ(search.numResults(), 24u);
	ASSERT_EQ(copy.numResults(), 22u);
	EXPECT_EQ(copy.resultAt(8), search.resultAt(9));
	EXPECT_EQ(copy.resultAt(12), search.resultAt(14));
	Search restored(copy.validTypes());
	restored.stuff(copy.typedResults());
	restored.search(mem, 0);
	EXPECT_EQ(restored.typedResults(), copy.typedResults());
}

struct SearchTestParam {
	vector<pair<int64_t, vector<uint8_t>>> searches;
	map<SearchResult, unordered_set<DataType>> results;
	shared_ptr<TypedSearchResult> uniqueResult{};
	vector<DataType> types{
		"<u4", ">u4", "><u4", "<>u4",
		"<i4", ">i4", "><i4", "<>i4",
		"<d4", ">d4", "><d4", "<>d4",
		"<n4", ">n4", "><n4", "<>n4",
		"<u3", ">u3",
		"<i3", ">i3",
		"<d3", ">d3",
		"<n3", ">n3",
		"<u2", ">u2",
		"<i2", ">i2",
		"<d2", ">d2",
		"|u1", "|i1", "|d1"
	};
};

class SearchTest : public TestWithParam<SearchTestParam> {
public:
	virtual void SetUp() override;

	Search search;

	vector<SearchResult> untypedResults;
	vector<TypedSearchResult> typedResults;
};

void SearchTest::SetUp() {
	const auto& param = GetParam();
	search = Search(param.types);
	AddressSpace mem;
	for (const auto& s : param.searches) {
		vector<uint8_t> mem2 = s.second;
		mem.reset();
		mem.addBlock(0, mem2.size(), static_cast<void*>(&mem2.front()));
		ASSERT_TRUE(mem.ok());
		search.search(mem, s.first);
	}

	for (const auto& result : param.results) {
		untypedResults.emplace_back(result.first);
	}

	auto last = unique(untypedResults.begin(), untypedResults.end());
	untypedResults.erase(last, untypedResults.end());

	for (const auto& result : param.results) {
		for (const auto& type : result.second) {
			typedResults.emplace_back(result.first, type);
		}
	}
}

TEST_P(SearchTest, Value) {
	EXPECT_THAT(search.results(), UnorderedElementsAreArray(untypedResults));
	EXPECT_THAT(search.typedResults(), UnorderedElementsAreArray(typedResults));
}

TEST_P(SearchTest, UniqueResult) {
	const auto& param = GetParam();
	if (param.uniqueResult) {
		EXPECT_TRUE(search.hasUniqueResult());
		EXPECT_EQ(search.uniqueResult(), *param.uniqueResult);
	} else {
		EXPECT_FALSE(search.hasUniqueResult());
	}
}

#define INSTANTIATE_SEARCH_TEST_CASE(NAME, ...) \
	INSTANTIATE_TEST_CASE_P(NAME, SearchTest, Values(SearchTestParam{ __VA_ARGS__ }));


INSTANTIATE_SEARCH_TEST_CASE(NoMatch,
	{
		{ 10, { 0, 0, 0, 0 } }
	},
	{}
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatch,
	{
		{ 1, { 1, 99, 99, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {"|d1", "|u1", "|i1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"|u1"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatchBcd,
	{
		{ 10, { 16, 99, 99, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {"|d1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"|d1"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatchN,
	{
		{ -1, { 255, 99, 99, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {"|i1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"|i1"})
)

INSTANTIATE_SEARCH_TEST_CASE(BiasMatch1,
	{
		{ 0, { 1, 99, 99, 99 } }
	},
	{
		{ { 0, 1, 1, 1 }, {"|d1", "|u1", "|i1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 1 }, DataType{"|u1"})
)

INSTANTIATE_SEARCH_TEST_CASE(BiasMatchN1,
	{
		{ 2, { 1, 99, 99, 99 } }
	},
	{
		{ { 0, 1, 1, -1}, {"|d1", "|u1", "|i1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, -1 }, DataType{"|u1"})
)

INSTANTIATE_SEARCH_TEST_CASE(MultMatch2,
	{
		{ 2, { 4, 99, 99, 99 } }
	},
	{
		{ { 0, 2, 1, 0 }, {"|d1", "|u1", "|i1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 2, 1, 0 }, DataType{"|u1"})
)

INSTANTIATE_SEARCH_TEST_CASE(MultMatch4,
	{
		{ 2, { 8, 99, 99, 99 } }
	},
	{
		{ { 0, 4, 1, 0 }, {"|d1", "|u1", "|i1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 4, 1, 0 }, DataType{"|u1"})
)

INSTANTIATE_SEARCH_TEST_CASE(DivMatch10,
	{
		{ 10, { 1, 99, 99, 99 } }
	},
	{
		{ { 0, 1, 10, 0 }, {"|u1", "|i1"} },
		{ { 0, 1, 16, 0 }, {"|d1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 10, 0 }, DataType{"|u1"})
)

INSTANTIATE_SEARCH_TEST_CASE(DivMatch16,
	{
		{ 16, { 1, 99, 99, 99 } }
	},
	{
		{ { 0, 1, 16, 0 }, {"|u1", "|i1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 16, 0 }, DataType{"|u1"})
)

INSTANTIATE_SEARCH_TEST_CASE(DivMatch100,
	{
		{ 100, { 1, 199, 199, 199 } }
	},
	{
		{ { 0, 1, 100, 0 }, {"|u1", "|i1"} },
		{ { 0, 1, 256, 0 }, {"|d1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 100, 0 }, DataType{"|u1"})
)

INSTANTIATE_SEARCH_TEST_CASE(DivMatch100Bcd,
	{
		{ 100, { 16, 199, 199, 199 } }
	},
	{
		{ { 0, 1, 16, 0 }, {"|d1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 16, 0 }, DataType{"|d1"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatch16Le,
	{
		{ 513, { 1, 2, 99, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {"<u2", "<i2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"<u2"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatch16Be,
	{
		{ 513, { 2, 1, 99, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {">u2", ">i2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{">u2"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatchBcd16Le,
	{
		{ 102, { 2, 1, 99, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {"<d2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"<d2"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatchBcd16Be,
	{
		{ 201, { 2, 1, 99, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {">d2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{">d2"})
)

INSTANTIATE_SEARCH_TEST_CASE(BiasMatch116,
	{
		{ 511, { 0, 2, 99, 99 } }
	},
	{
		{ { 0, 1, 1, 1 }, {"<u2", "<i2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 1 }, DataType{"<u2"})
)

INSTANTIATE_SEARCH_TEST_CASE(BiasMatchN116,
	{
		{ 511, { 254, 1, 99, 99 } }
	},
	{
		{ { 0, 1, 1, -1 }, {"<u2", "<i2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, -1 }, DataType{"<u2"})
)

INSTANTIATE_SEARCH_TEST_CASE(MultMatch216,
	{
		{ 128, { 0, 1, 99, 99 } }
	},
	{
		{ { 0, 2, 1, 0 }, {"<u2", "<i2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 2, 1, 0 }, DataType{"<u2"})
)

INSTANTIATE_SEARCH_TEST_CASE(MultMatch416,
	{
		{ 64, { 0, 1, 99, 99 } }
	},
	{
		{ { 0, 4, 1, 0 }, {"<u2", "<i2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 4, 1, 0 }, DataType{"<u2"})
)

INSTANTIATE_SEARCH_TEST_CASE(2ExactMatch1,
	{
		{ 1, { 1, 99, 99, 99 } },
		{ 1, { 1, 99, 99, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {"|d1", "|u1", "|i1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"|u1"})
)

INSTANTIATE_SEARCH_TEST_CASE(2ExactMatch12,
	{
		{ 1, { 1, 99, 99, 99 } },
		{ 2, { 2, 99, 99, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {"|d1", "|u1", "|i1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"|u1"})
)

INSTANTIATE_SEARCH_TEST_CASE(2NoOverlap,
	{
		{ 1, { 1, 99, 99, 99 } },
		{ 2, { 99, 2, 99, 99 } }
	},
	{}
)

INSTANTIATE_SEARCH_TEST_CASE(OddSize24Le,
	{
		{ 0x010203, { 3, 2, 1, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {"<u3", "<i3"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"<u3"})
)

INSTANTIATE_SEARCH_TEST_CASE(OddSize24Be,
	{
		{ 0x010203, { 1, 2, 3, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {">u3", ">i3"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{">u3"})
)

INSTANTIATE_SEARCH_TEST_CASE(OddSizeBcd24Le,
	{
		{ 10203, { 3, 2, 1, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {"<d3"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"<d3"})
)

INSTANTIATE_SEARCH_TEST_CASE(OddSizeBcd24Be,
	{
		{ 10203, { 1, 2, 3, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {">d3"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{">d3"})
)

INSTANTIATE_SEARCH_TEST_CASE(OddSizeLnbcd24Le,
	{
		{ 123, { 3, 2, 1, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {"<n3"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"<n3"})
)

INSTANTIATE_SEARCH_TEST_CASE(OddSizeLnbcd24Be,
	{
		{ 123, { 1, 2, 3, 99 } }
	},
	{
		{ { 0, 1, 1, 0 }, {">n3"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{">n3"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatch32Le,
	{
		{ 0x01020304, { 4, 3, 2, 1 } }
	},
	{
		{ { 0, 1, 1, 0 }, {"<u4", "<i4"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"<u4"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatch32Be,
	{
		{ 0x01020304, { 1, 2, 3, 4 } }
	},
	{
		{ { 0, 1, 1, 0 }, {">u4", ">i4"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{">u4"})
)

INSTANTIATE_SEARCH_TEST_CASE(NoTypes,
	{
		{ 0, { 0, 0, 0, 0 } }
	},
	{},
	{},
	{}
)

INSTANTIATE_SEARCH_TEST_CASE(DivMatchLnbcd,
	{
		{ 10, { 255, 0, 1, 0 } }
	},
	{
		{ { 1, 1, 1, 0 }, {"<n2"} },
		{ { 1, 1, 10, 0 }, {">n2"} },
		{ { 2, 1, 10, 0 }, {"<n2"} },
		{ { 2, 1, 1, 0 }, {">n2"} }
	},
	{},
	{">n2", "<n2"}

)
INSTANTIATE_SEARCH_TEST_CASE(ExactMatch1End,
	{
		{ 1, { 99, 99, 99, 1 } }
	},
	{
		{ { 3, 1, 1, 0 }, {"|d1", "|u1", "|i1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 3, 1, 1, 0 }, DataType{"|u1"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatchBcdEnd,
	{
		{ 10, { 99, 99, 99, 16 } }
	},
	{
		{ { 3, 1, 1, 0 }, {"|d1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 3, 1, 1, 0 }, DataType{"|d1"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatch16LeEnd,
	{
		{ 513, { 99, 99, 1, 2 } }
	},
	{
		{ { 2, 1, 1, 0 }, {"<u2", "<i2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 2, 1, 1, 0 }, DataType{"<u2"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatch16BeEnd,
	{
		{ 513, { 99, 99, 2, 1 } }
	},
	{
		{ { 2, 1, 1, 0 }, {">u2", ">i2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 2, 1, 1, 0 }, DataType{">u2"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatchBcd16LeEnd,
	{
		{ 102, { 99, 99, 2, 1 } }
	},
	{
		{ { 2, 1, 1, 0 }, {"<d2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 2, 1, 1, 0 }, DataType{"<d2"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatchBcd16BeEnd,
	{
		{ 201, { 99, 99, 2, 1 } }
	},
	{
		{ { 2, 1, 1, 0 }, {">d2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 2, 1, 1, 0 }, DataType{">d2"})
)

INSTANTIATE_SEARCH_TEST_CASE(OddSize24LeEnd,
	{
		{ 0x010203, { 99, 3, 2, 1 } }
	},
	{
		{ { 1, 1, 1, 0 }, {"<u3", "<i3"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 1, 1, 1, 0 }, DataType{"<u3"})
)

INSTANTIATE_SEARCH_TEST_CASE(OddSize24BeEnd,
	{
		{ 0x010203, { 99, 1, 2, 3 } }
	},
	{
		{ { 1, 1, 1, 0 }, {">u3", ">i3"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 1, 1, 1, 0 }, DataType{">u3"})
)

INSTANTIATE_SEARCH_TEST_CASE(OddSizeBcd24LeEnd,
	{
		{ 10203, { 99, 3, 2, 1 } }
	},
	{
		{ { 1, 1, 1, 0 }, {"<d3"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 1, 1, 1, 0 }, DataType{"<d3"})
)

INSTANTIATE_SEARCH_TEST_CASE(OddSizeBcd24BeEnd,
	{
		{ 10203, { 99, 1, 2, 3 } }
	},
	{
		{ { 1, 1, 1, 0 }, {">d3"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 1, 1, 1, 0 }, DataType{">d3"})
)

INSTANTIATE_SEARCH_TEST_CASE(OddSizeLnbcd24LeEnd,
	{
		{ 123, { 99, 3, 2, 1 } }
	},
	{
		{ { 1, 1, 1, 0 }, {"<n3"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 1, 1, 1, 0 }, DataType{"<n3"})
)

INSTANTIATE_SEARCH_TEST_CASE(OddSizeLnbcd24BeEnd,
	{
		{ 123, { 99, 1, 2, 3 } }
	},
	{
		{ { 1, 1, 1, 0 }, {">n3"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 1, 1, 1, 0 }, DataType{">n3"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatch16LeMisaligned,
	{
		{ 513, { 99, 1, 2, 99 } }
	},
	{
		{ { 1, 1, 1, 0 }, {"<u2", "<i2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 1, 1, 1, 0 }, DataType{"<u2"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatch16BeMisaligned,
	{
		{ 513, { 99, 2, 1, 99 } }
	},
	{
		{ { 1, 1, 1, 0 }, {">u2", ">i2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 1, 1, 1, 0 }, DataType{">u2"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatch16LeWide,
	{
		{ 515, { 3, 2, 0, 0 } }
	},
	{
		{ { 0, 1, 1, 0 }, {"<u2", "<i2", "<u3", "<i3", "<u4", "<i4"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"<u4"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatch16BeWide,
	{
		{ 515, { 0, 0, 2, 3 } }
	},
	{
		{ { 0, 1, 1, 0 }, {">u4", ">i4"} },
		{ { 1, 1, 1, 0 }, {">u3", ">i3"} },
		{ { 2, 1, 1, 0 }, {">u2", ">i2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{">u4"})
)

INSTANTIATE_SEARCH_TEST_CASE(ExactMatch16BeHalfWide,
	{
		{ 515, { 99, 0, 2, 3 } }
	},
	{
		{ { 1, 1, 1, 0 }, {">u3", ">i3"} },
		{ { 2, 1, 1, 0 }, {">u2", ">i2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 1, 1, 1, 0 }, DataType{">u3"})
)

INSTANTIATE_SEARCH_TEST_CASE(NoExtraMatch16BeWide,
	{
		{ 515, { 0, 99, 2, 3 } }
	},
	{
		{ { 2, 1, 1, 0 }, {">u2", ">i2"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 2, 1, 1, 0 }, DataType{">u2"})
)

INSTANTIATE_SEARCH_TEST_CASE(TypeNarrow,
	{
		{ 1, { 0, 1, 102, 103 } },
		{ 1, { 99, 1, 102, 103 } }
	},
	{
		{ { 1, 1, 1, 0 }, {"|u1", "|i1", "|d1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 1, 1, 1, 0 }, DataType{"|u1"})
)

INSTANTIATE_SEARCH_TEST_CASE(UniqueOrderU,
	{
		{ 1, { 1, 101, 102, 103 } },
	},
	{
		{ { 0, 1, 1, 0 }, {"|u1", "|i1", "|d1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"|u1"}),
	{ "|u1", "|i1", "|d1" }
)

INSTANTIATE_SEARCH_TEST_CASE(UniqueOrderI,
	{
		{ 1, { 1, 101, 102, 103 } },
	},
	{
		{ { 0, 1, 1, 0 }, {"|u1", "|i1", "|d1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"|i1"}),
	{ "|i1", "|u1", "|d1" }
)

INSTANTIATE_SEARCH_TEST_CASE(UniqueOrderD,
	{
		{ 1, { 1, 101, 102, 103 } },
	},
	{
		{ { 0, 1, 1, 0 }, {"|u1", "|i1", "|d1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"|d1"}),
	{ "|d1", "|u1", "|i1" }
)

INSTANTIATE_SEARCH_TEST_CASE(WidestUniqueBe,
	{
		{ 99, { 0, 0, 0, 99 } },
	},
	{
		{ { 0, 1, 1, 0 }, {">u4", ">i4"} },
		{ { 1, 1, 1, 0 }, {">u3", ">i3"} },
		{ { 2, 1, 1, 0 }, {">u2", ">i2"} },
		{ { 3, 1, 1, 0 }, {"|u1", "|i1"} }
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{">u4"})
)

INSTANTIATE_SEARCH_TEST_CASE(WidestUniqueLe,
	{
		{ 99, { 99, 0, 0, 0 } },
	},
	{
		{ { 0, 1, 1, 0 }, {"<u4", "<i4", "<u3", "<i3", "<u2", "<i2", "|u1", "|i1"} },
	},
	make_shared<TypedSearchResult>(SearchResult{ 0, 1, 1, 0 }, DataType{"<u4"})
)

struct DeltaTestParam {
	vector<pair<Operation, int64_t>> ops;
	vector<vector<uint8_t>> memory;
	vector<pair<SearchResult, unordered_set<DataType>>> results;
	vector<DataType> types{
		"|u1", "|i1",
		"<u2", "<i2",
		">u2", ">i2",
		"<u4", "<i4",
		">u4", ">i4"
	};
};

class DeltaTest : public TestWithParam<DeltaTestParam> {
};

TEST_P(DeltaTest, Delta) {
	const auto& param = GetParam();
	Search search(param.types);
	AddressSpace mem;
	AddressSpace memOld;
	ASSERT_EQ(param.ops.size() + 1, param.memory.size());
	ASSERT_GE(param.ops.size(), 1);

	vector<uint8_t> mem2;
	vector<uint8_t> memOld2 = param.memory[0];

	memOld.addBlock(0, memOld2.size(), static_cast<void*>(&memOld2.front()));

	size_t i;
	for (i = 0; i < param.ops.size(); ++i) {
		mem2 = param.memory[i + 1];
		mem.reset();
		mem.addBlock(0, mem2.size(), static_cast<void*>(&mem2.front()));
		ASSERT_TRUE(mem.ok());
		ASSERT_TRUE(memOld.ok());
		search.delta(mem, memOld, param.ops[i].first, param.ops[i].second);
		memOld2 = move(mem2);
		memOld.reset();
		memOld.addBlock(0, memOld2.size(), static_cast<void*>(&memOld2.front()));
	}

	vector<SearchResult> halfResults;
	halfResults.reserve(param.results.size());
	for (const auto& result : param.results) {
		halfResults.emplace_back(result.first);
	}

	auto last = unique(halfResults.begin(), halfResults.end());
	halfResults.erase(last, halfResults.end());

	vector<TypedSearchResult> expandedResults;
	for (const auto& result : param.results) {
		for (const auto& type : result.second) {
			expandedResults.emplace_back(result.first, type);
		}
	}

	EXPECT_THAT(search.results(), UnorderedElementsAreArray(halfResults));
	EXPECT_THAT(search.typedResults(), UnorderedElementsAreArray(expandedResults));
}

#define INSTANTIATE_DELTA_TEST_CASE(NAME, ...) \
	INSTANTIATE_TEST_CASE_P(NAME, DeltaTest, Values(DeltaTestParam{ __VA_ARGS__ }));

using O = Operation;

INSTANTIATE_DELTA_TEST_CASE(Equal1,
	{ { O::ZERO, 0 } },
	{
		{ 100, 101, 102, 103 },
		{ 100, 100, 100, 100 }
	},
	{
		{ { 0, 1, 1, 0 }, {"|i1", "|u1"} }
	}
)

INSTANTIATE_DELTA_TEST_CASE(Equal2,
	{ { O::ZERO, 0 } },
	{
		{ 100, 101, 102, 103 },
		{ 100, 101, 100, 100 }
	},
	{
		{ { 0, 1, 1, 0 }, {"|i1", "|u1", "<i2", "<u2", ">i2", ">u2"} },
		{ { 1, 1, 1, 0 }, {"|i1", "|u1"} }
	}
)

INSTANTIATE_DELTA_TEST_CASE(Less,
	{ { O::NEGATIVE, 0 } },
	{
		{ 100, 101, 102, 103 },
		{ 99, 101, 102, 103 }
	},
	{
		{ { 0, 1, 1, 0 }, {"|i1", "|u1", "<i2", "<u2", ">i2", ">u2", "<i4", "<u4", ">i4", ">u4"} }
	}
)

INSTANTIATE_DELTA_TEST_CASE(Greater,
	{ { O::POSITIVE, 0 } },
	{
		{ 100, 101, 102, 103 },
		{ 101, 101, 102, 103 }
	},
	{
		{ { 0, 1, 1, 0 }, {"|i1", "|u1", "<i2", "<u2", ">i2", ">u2", "<i4", "<u4", ">i4", ">u4"} }
	}
)

INSTANTIATE_DELTA_TEST_CASE(LessAcross,
	{ { O::NEGATIVE, 0 } },
	{
		{ 100, 101, 102, 103 },
		{ 101, 100, 102, 103 }
	},
	{
		{ { 0, 1, 1, 0 }, {"<i2", "<u2", "<i4", "<u4"} },
		{ { 1, 1, 1, 0 }, {"|i1", "|u1", "<i2", "<u2", ">i2", ">u2"} }
	}
)

INSTANTIATE_DELTA_TEST_CASE(GreaterAcross,
	{ { O::POSITIVE, 0 } },
	{
		{ 100, 101, 102, 103 },
		{ 99, 102, 102, 103 }
	},
	{
		{ { 0, 1, 1, 0 }, {"<i2", "<u2", "<i4", "<u4"} },
		{ { 1, 1, 1, 0 }, {"|i1", "|u1", "<i2", "<u2", ">i2", ">u2"} }
	}
)

INSTANTIATE_DELTA_TEST_CASE(Less1,
	{ { O::EQUAL, -1 } },
	{
		{ 100, 101, 102, 103 },
		{ 99, 101, 102, 103 }
	},
	{
		{ { 0, 1, 1, 0 }, {"|i1", "|u1", "<i2", "<u2", "<i4", "<u4"} }
	}
)

INSTANTIATE_DELTA_TEST_CASE(Greater1,
	{ { O::EQUAL, 1 } },
	{
		{ 100, 101, 102, 103 },
		{ 101, 101, 102, 103 }
	},
	{
		{ { 0, 1, 1, 0 }, {"|i1", "|u1", "<i2", "<u2", "<i4", "<u4"} }
	}
)

INSTANTIATE_DELTA_TEST_CASE(GreaterGreaterMatch,
	{
		{ O::POSITIVE, 0 },
		{ O::POSITIVE, 0 }
	},
	{
		{ 100, 101, 102, 103 },
		{ 101, 101, 102, 103 },
		{ 102, 101, 102, 103 }
	},
	{
		{ { 0, 1, 1, 0 }, {"|i1", "|u1", "<i2", "<u2", ">i2", ">u2", "<i4", "<u4", ">i4", ">u4"} }
	}
)

INSTANTIATE_DELTA_TEST_CASE(GreaterLessMatch,
	{
		{ O::POSITIVE, 0 },
		{ O::NEGATIVE, 0 }
	},
	{
		{ 100, 101, 102, 103 },
		{ 101, 101, 102, 103 },
		{ 99, 101, 102, 103 }
	},
	{
		{ { 0, 1, 1, 0 }, {"|i1", "|u1", "<i2", "<u2", ">i2", ">u2", "<i4", "<u4", ">i4", ">u4"} }
	}
)

INSTANTIATE_DELTA_TEST_CASE(GreaterGreaterNoMatch,
	{
		{ O::POSITIVE, 0 },
		{ O::POSITIVE, 0 }
	},
	{
		{ 100, 101, 102, 103 },
		{ 101, 101, 102, 103 },
		{ 101, 101, 102, 103 }
	},
	{}
)

INSTANTIATE_DELTA_TEST_CASE(GreaterOffset,
	{ { O::POSITIVE, 0 } },
	{
		{ 100, 101, 102, 103 },
		{ 100, 101, 104, 103 }
	},
	{
		{ { 0, 1, 1, 0 }, {"<i4", "<u4", ">i4", ">u4"} },
		{ { 1, 1, 1, 0 }, {"<i2", "<u2", ">i2", ">u2"} },
		{ { 2, 1, 1, 0 }, {"|i1", "|u1", "<i2", "<u2", ">i2", ">u2"} }
	}
)

INSTANTIATE_DELTA_TEST_CASE(GreaterGreaterOffset,
	{
		{ O::POSITIVE, 0 },
		{ O::POSITIVE, 0 }
	},
	{
		{ 100, 101, 102, 103 },
		{ 101, 101, 104, 103 },
		{ 101, 101, 105, 103 }
	},
	{
		{ { 0, 1, 1, 0 }, {"<i4", "<u4", ">i4", ">u4"} },
		{ { 1, 1, 1, 0 }, {"<i2", "<u2", ">i2", ">u2"} },
		{ { 2, 1, 1, 0 }, {"|i1", "|u1", "<i2", "<u2", ">i2", ">u2"} }
	}
)

}
