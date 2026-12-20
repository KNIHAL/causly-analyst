"""DELETE /artifacts/{id}: removes the record and its files, but never files outside our output folder."""
from fastapi.testclient import TestClient

from artifacts_visualization.output_dirs import charts_dir
from desktop_runtime.main import RUNTIME, app

client = TestClient(app)


def _finalize(path, title="t"):
    return RUNTIME.artifacts.finalize(
        artifact_type="chart", title=title, file_path=str(path), generator_config={}
    )["id"]


def test_delete_removes_record_and_chart_files():
    charts_dir().mkdir(parents=True, exist_ok=True)
    html = charts_dir() / "chart_bar_1_aaaaaaaa.html"
    side = charts_dir() / "chart_bar_1_aaaaaaaa.payload.json"
    html.write_text("<html></html>")
    side.write_text("{}")
    artifact_id = _finalize(html)
    assert client.delete(f"/artifacts/{artifact_id}").status_code == 204
    assert client.get(f"/artifacts/{artifact_id}").status_code == 404
    assert not html.exists() and not side.exists()


def test_delete_never_touches_files_outside_the_output_folder(tmp_path):
    outside = tmp_path / "precious.csv"
    outside.write_text("a,b\n1,2\n")
    artifact_id = _finalize(outside)
    assert client.delete(f"/artifacts/{artifact_id}").status_code == 204
    assert outside.exists()
    assert client.get(f"/artifacts/{artifact_id}").status_code == 404


def test_delete_missing_file_still_removes_the_record():
    artifact_id = _finalize(charts_dir() / "chart_bar_2_bbbbbbbb.html")
    assert client.delete(f"/artifacts/{artifact_id}").status_code == 204


def test_delete_unknown_id_is_404():
    assert client.delete("/artifacts/987654").status_code == 404
