from artifacts_visualization import exporters


def test_report_handles_markdown_chart_and_user_name(monkeypatch, tmp_path):
    monkeypatch.setattr(exporters, "_exports_dir", lambda: str(tmp_path))
    sections = [{
        "heading": "Findings <2026>",
        "body": "**East** & south met target.\n\n| Region | Total |\n|---|---|\n| east | 2,064 |\n- one",
        "chart_data": {"type": "bar", "labels": ["east"], "series": [{"name": "amount", "data": [2064]}]},
    }]

    first = exporters.export_report("Sales", sections, file_name="Monthly: sales.pdf")
    second = exporters.export_report("Sales", sections, file_name="Monthly: sales.pdf")

    assert first.endswith("Monthly  sales.pdf") and second.endswith("Monthly  sales (2).pdf")
    assert open(first, "rb").read(5) == b"%PDF-"


def test_table_rows_are_not_left_as_text():
    flow = exporters._blocks("| a | b |\n|---|---|\n| 1 | 2 |")

    assert [type(f).__name__ for f in flow] == ["Table", "Spacer"]
