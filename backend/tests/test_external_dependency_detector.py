from __future__ import annotations

from pathlib import Path

from app.services.external_dependency_detector import ExternalDependencyDetector


def test_detects_libraries_and_http_apis_in_supported_files(tmp_path: Path) -> None:
    source = tmp_path / "integration.py"
    source.write_text(
        "import requests\nurl = 'https://api.example.test/v1/items'\n",
        encoding="utf-8",
    )
    (tmp_path / "notes.txt").write_text("import requests\n", encoding="utf-8")

    dependencies = ExternalDependencyDetector().detect(tmp_path)

    assert [(dependency.name, dependency.kind, dependency.line) for dependency in dependencies] == [
        ("requests", "library", 1),
        ("api.example.test", "api", 2),
    ]
