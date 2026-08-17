from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    project_root: Path = Path(__file__).resolve().parents[2]
    data_dir: Path = project_root / "data"
    db_path: Path = data_dir / "codeoracle.db"
    models_dir: Path = data_dir / "models"
    repos_dir: Path = data_dir / "repos"

    @staticmethod
    def from_env() -> "Settings":
        return Settings()


settings = Settings.from_env()
