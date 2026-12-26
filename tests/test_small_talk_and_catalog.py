import pytest

from desktop_runtime import main as runtime


@pytest.mark.parametrize(
    "text", ["Hello", "hi!", "Hey", "thanks", "Thank you!", "ok", "who are you?", "Namaste", "what can you do"]
)
def test_small_talk_is_recognised(text):
    assert runtime.is_small_talk(text)


@pytest.mark.parametrize(
    "text",
    [
        "hello, how many orders are paid?",
        "Status ke hisaab se orders ki count",
        "show me sales by region",
        "ok now count the rows",
        "",
        "hi " * 30,
    ],
)
def test_real_questions_are_not_small_talk(text):
    assert not runtime.is_small_talk(text)


class _Connector:
    def __init__(self, names):
        self._names = names

    def list_entities(self):
        return self._names


class _Registry:
    def __init__(self, sources):
        self._sources = sources

    def list_sources(self):
        return list(self._sources)

    def get_connector(self, name):
        return _Connector(self._sources[name])


def test_small_catalog_lists_every_table():
    block = runtime.data_sources_block(_Registry({"csv": ["a.csv", "b.csv"]}))
    assert "csv/a.csv, csv/b.csv" in block and "more" not in block


def test_large_catalog_is_shortened_with_a_search_hint():
    names = [f"t{i}" for i in range(60)]
    block = runtime.data_sources_block(_Registry({"shop": names}))
    assert "shop/t0" in block and "shop/t59" not in block
    assert "find_data" in block and f"+{60 - runtime.LARGE_CATALOG_PER_SOURCE} more" in block


def test_no_sources():
    assert "No data files" in runtime.data_sources_block(_Registry({}))
