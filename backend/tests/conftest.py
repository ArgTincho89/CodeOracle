from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base


@pytest.fixture
def git_repository(tmp_path: Path) -> Path:
    repository = tmp_path / "sample-repository"
    repository.mkdir()
    _git(repository, "init", "-q")
    _git(repository, "config", "user.name", "Test Author")
    _git(repository, "config", "user.email", "test@example.com")
    return repository


@pytest.fixture
def sqlite_session_factory(tmp_path: Path):
    database_path = tmp_path / "test.sqlite3"
    test_engine = create_engine(f"sqlite:///{database_path}", future=True)
    Base.metadata.create_all(bind=test_engine)
    factory = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)
    yield factory
    test_engine.dispose()


def _git(repository: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repository), *args], check=True, capture_output=True, text=True)
