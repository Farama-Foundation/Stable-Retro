from pathlib import Path

import pytest

DUMMY = str(Path(__file__).resolve().parents[1] / "dummy.json")


@pytest.mark.parametrize("generate_test_env", ["Dr88-FamiconIntro"], indirect=True)
def test_search_row_access(generate_test_env):
    env = generate_test_env(info=DUMMY, scenario=DUMMY)
    env.reset()
    search = env.data.searches["test"]
    search.delta("equal", 0)
    count = search.num_results()
    assert count > 4096
    assert search.result_at(0)[0][0] < search.result_at(count - 1)[0][0]
    with pytest.raises(IndexError):
        search.result_at(count)

    search.search(0)
    expected = search.typed_results()
    assert expected
    index = 0
    for key, types in expected:
        rows = [search.result_at(index + offset) for offset in range(len(types))]
        assert all(row[0] == key for row in rows)
        assert {row[1] for row in rows} == set(types)
        index += len(types)
    assert index == search.num_results()
