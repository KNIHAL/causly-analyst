import pandas as pd

from connectors.registry import DatasetRegistry
from desktop_runtime import main


class Log:
    name = "notion"

    def fetch(self, entity, **kwargs):
        assert entity == "Demo Change Log"
        return pd.DataFrame({"a": [1]})


def test_source_slash_entity_reference_is_accepted():
    registry = DatasetRegistry()
    registry.register_connector(Log())

    assert registry.fetch_dataset("notion/Demo Change Log", "Demo Change Log").source == "notion"
    assert len(registry.query("notion/Demo Change Log", "")) == 1


def test_only_why_questions_get_the_investigation_steps():
    for question in ("Why did revenue drop?", "revenue kyun gira?", "What caused this?"):
        assert main._WHY.search(question), question
    assert not main._WHY.search("Total revenue by region")
