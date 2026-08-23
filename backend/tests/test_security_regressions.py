from __future__ import annotations

import io
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api import routes
from app.main import app
from app.services.scanner_service import safe_extract_tar


@pytest.mark.parametrize("entry_type", ["traversal", "symlink", "hardlink"])
def test_safe_archive_extraction_rejects_unsafe_entries(tmp_path: Path, entry_type: str) -> None:
    archive_buffer = io.BytesIO()
    with tarfile.open(fileobj=archive_buffer, mode="w") as archive:
        member = tarfile.TarInfo("../outside.py" if entry_type == "traversal" else "link.py")
        if entry_type == "traversal":
            member.size = 1
            archive.addfile(member, io.BytesIO(b"x"))
        elif entry_type == "symlink":
            member.type = tarfile.SYMTYPE
            member.linkname = "outside.py"
            archive.addfile(member)
        else:
            member.type = tarfile.LNKTYPE
            member.linkname = "outside.py"
            archive.addfile(member)
    archive_buffer.seek(0)

    with tarfile.open(fileobj=archive_buffer, mode="r") as archive:
        with pytest.raises(ValueError, match="Unsafe commit archive entry"):
            safe_extract_tar(archive, tmp_path / "root")


def test_api_rejects_repository_paths_outside_allowlist(monkeypatch, tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    forbidden = tmp_path / "forbidden"
    allowed.mkdir()
    forbidden.mkdir()
    monkeypatch.setattr(routes, "settings", SimpleNamespace(allowed_repository_roots=(allowed,)))

    response = TestClient(app).get("/api/index", params={"repo_path": str(forbidden)})

    assert response.status_code == 400
    assert "outside configured allowed roots" in response.json()["detail"]


def test_cors_does_not_allow_arbitrary_origins() -> None:
    response = TestClient(app).get("/health", headers={"Origin": "https://attacker.example"})

    assert response.headers.get("access-control-allow-origin") is None
