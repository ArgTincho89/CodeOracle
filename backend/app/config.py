from __future__ import annotations

import dataclasses
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    project_root: Path = Path(__file__).resolve().parents[2]
    data_dir: Path = project_root / "data"
    db_path: Path = data_dir / "codeoracle.db"
    models_dir: Path = data_dir / "models"
    repos_dir: Path = data_dir / "repos"
    cors_origins: tuple[str, ...] = (
        "http://localhost",
        "http://localhost:5173",
        "http://127.0.0.1",
        "http://127.0.0.1:5173",
    )
    allowed_repository_roots: tuple[Path, ...] = (project_root, data_dir / "repos")

    @staticmethod
    def from_env() -> "Settings":
        defaults = Settings()
        origins = tuple(item.strip() for item in os.getenv("CODEORACLE_CORS_ORIGINS", "").split(",") if item.strip())
        roots = tuple(Path(item.strip()).expanduser().resolve() for item in os.getenv("CODEORACLE_ALLOWED_REPOSITORY_ROOTS", "").split(os.pathsep) if item.strip())
        return dataclasses.replace(
            defaults,
            cors_origins=origins or defaults.cors_origins,
            allowed_repository_roots=roots or defaults.allowed_repository_roots,
        )


settings = Settings.from_env()
