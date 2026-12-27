from types import SimpleNamespace

from fastapi.testclient import TestClient

from desktop_runtime import main


def test_saving_twice_keeps_one_copy_and_never_overwrites(monkeypatch, tmp_path):
    source = tmp_path / "report.pdf"
    source.write_bytes(b"new")
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "report.pdf").write_bytes(b"someone else's")
    record = {"file_path": str(source)}
    monkeypatch.setattr(main, "RUNTIME", SimpleNamespace(artifacts=SimpleNamespace(get=lambda _: record)))
    monkeypatch.setattr(main, "_downloads_dir", lambda: downloads)
    client = TestClient(main.app)

    first, second = client.post("/artifacts/1/save").json(), client.post("/artifacts/1/save").json()

    assert first == second == {"path": str(downloads / "report (2).pdf")}
    assert (downloads / "report.pdf").read_bytes() == b"someone else's"
    assert len(list(downloads.iterdir())) == 2
