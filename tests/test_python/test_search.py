from pathlib import Path

import pytest

from stable_retro._retro import Search
from stable_retro.data import GameData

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


@pytest.mark.parametrize("generate_test_env", ["Dr88-FamiconIntro"], indirect=True)
def test_named_search_lifetime(generate_test_env):
    env = generate_test_env(info=DUMMY, scenario=DUMMY)
    env.reset()
    data = env.data
    search = data.searches["test"]
    with pytest.raises(KeyError, match="test"):
        search.result_at(0)
    with pytest.raises(KeyError, match="test"):
        data.get_search("test")

    search.delta("equal", 0)
    first = search.result_at(0)
    handles = (search, data.get_search("test"), data.list_searches()["test"])
    read_row = search.result_at
    for handle in handles:
        assert handle.result_at(0) == first

    del data.searches["test"]
    with pytest.raises(KeyError, match="test"):
        read_row(0)
    for handle in handles:
        with pytest.raises(KeyError, match="test"):
            handle.num_results()
        with pytest.raises(KeyError, match="test"):
            handle.result_at(0)
        with pytest.raises(KeyError, match="test"):
            handle.typed_results()

    search.delta("not-equal", 0)
    for handle in handles:
        assert handle.num_results() == 0
        with pytest.raises(IndexError):
            handle.result_at(0)


@pytest.mark.parametrize("generate_test_env", ["Dr88-FamiconIntro"], indirect=True)
def test_search_after_close(generate_test_env):
    env = generate_test_env(info=DUMMY, scenario=DUMMY)
    env.reset()
    search = env.data.searches["test"]
    search.delta("equal", 0)
    first = search.result_at(0)
    env.close()

    with pytest.raises(RuntimeError, match="closed"):
        search.search(0)
    with pytest.raises(RuntimeError, match="closed"):
        search.delta("equal", 0)
    assert search.result_at(0) == first


def test_native_search_ownership():
    data = GameData()
    data.search("empty", 0)
    handles = (data.get_search("empty"), data.list_searches()["empty"])
    del data
    for handle in (*handles, Search(), Search(["|u1"])):
        assert handle.num_results() == 0
        assert handle.typed_results() == []
        with pytest.raises(IndexError):
            handle.result_at(0)
