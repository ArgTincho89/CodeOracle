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
        "http://localhost:5174",
        "http://127.0.0.1",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
    )
    allowed_repository_roots: tuple[Path, ...] = (project_root, data_dir / "repos")
    # The repo-path allowlist is opt-in: it is only enforced when
    # CODEORACLE_ALLOWED_REPOSITORY_ROOTS is set. Local-first default = any path.
    enforce_repo_allowlist: bool = False

    # QA Oracle feature flags (togglable via env without a redeploy). When a flag
    # is off the corresponding endpoints return 404.
    feature_qa_oracle_impact_analysis: bool = True
    feature_qa_oracle_contract_analysis: bool = True
    feature_qa_oracle_test_recommendations: bool = True
    feature_qa_oracle_env_comparison: bool = True
    feature_qa_oracle_dashboard: bool = True

    @staticmethod
    def from_env() -> "Settings":
        defaults = Settings()
        origins = tuple(item.strip() for item in os.getenv("CODEORACLE_CORS_ORIGINS", "").split(",") if item.strip())
        roots = tuple(Path(item.strip()).expanduser().resolve() for item in os.getenv("CODEORACLE_ALLOWED_REPOSITORY_ROOTS", "").split(os.pathsep) if item.strip())
        return dataclasses.replace(
            defaults,
            cors_origins=origins or defaults.cors_origins,
            allowed_repository_roots=roots or defaults.allowed_repository_roots,
            enforce_repo_allowlist=bool(roots),
            feature_qa_oracle_impact_analysis=_flag("FEATURE_QA_ORACLE_IMPACT_ANALYSIS", defaults.feature_qa_oracle_impact_analysis),
            feature_qa_oracle_contract_analysis=_flag("FEATURE_QA_ORACLE_CONTRACT_ANALYSIS", defaults.feature_qa_oracle_contract_analysis),
            feature_qa_oracle_test_recommendations=_flag("FEATURE_QA_ORACLE_TEST_RECOMMENDATIONS", defaults.feature_qa_oracle_test_recommendations),
            feature_qa_oracle_env_comparison=_flag("FEATURE_QA_ORACLE_ENV_COMPARISON", defaults.feature_qa_oracle_env_comparison),
            feature_qa_oracle_dashboard=_flag("FEATURE_QA_ORACLE_DASHBOARD", defaults.feature_qa_oracle_dashboard),
        )


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


settings = Settings.from_env()
