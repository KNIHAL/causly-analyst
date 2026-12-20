"""Charts and exports are written under CAUSLY_OUTPUT_DIR (the app data folder), not the code folder."""
import os
from pathlib import Path

from artifacts_visualization import chart_html, exporters
from artifacts_visualization.output_dirs import ENV_OUTPUT_DIR, charts_dir, exports_dir


def test_dirs_follow_the_environment_variable(monkeypatch, tmp_path):
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(tmp_path))
    assert charts_dir() == tmp_path / "charts"
    assert exports_dir() == tmp_path / "exports" and exports_dir().is_dir()


def test_save_chart_defaults_to_the_output_folder(monkeypatch, tmp_path):
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(tmp_path))
    monkeypatch.setattr(chart_html, "render_html", lambda payload, title: "<html></html>")
    html_path, side_path = chart_html.save_chart({"type": "bar"}, "T")
    assert Path(html_path).parent == tmp_path / "charts" and Path(side_path).exists()


def test_exports_go_to_the_output_folder(monkeypatch, tmp_path):
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(tmp_path))
    assert Path(exporters._out_path("x", "csv")).parent == tmp_path / "exports"


def test_runtime_points_output_at_the_app_data_folder():
    from desktop_runtime import main

    assert Path(os.environ[ENV_OUTPUT_DIR]) == main.APP_DATA_DIR
