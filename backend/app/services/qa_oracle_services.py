"""QA Oracle service stubs.

This module provides minimal service shells used by the dependency-injection
container.  Each class declares the constructor signature expected by later
implementation phases; the bodies are intentionally empty because the actual
business logic belongs to Tasks 1.1-1.12 and Phase 2-4 tasks.
"""

from __future__ import annotations

from typing import Any


class GitDifferService:
    """Phase 1: compute aggregated git diffs between two refs."""

    def __init__(self, project_registry: Any = None) -> None:
        self.project_registry = project_registry


class SymbolExtractorService:
    """Phase 1: extract function/class symbols from source code."""

    def __init__(self) -> None:
        pass


class SymbolChangeDetector:
    """Phase 1: diff symbol sets into added/modified/deleted changes."""

    def __init__(self, symbol_extractor: Any = None) -> None:
        self.symbol_extractor = symbol_extractor


class BFSTraversalEngine:
    """Phase 1: breadth-first traversal of the dependency graph."""

    def __init__(self, graph_builder: Any) -> None:
        self.graph_builder = graph_builder


class CacheManager:
    """Phase 1: cache impact-analysis results with TTL."""

    def __init__(self, session: Any) -> None:
        self.session = session


class ImpactAnalysisService:
    """Phase 1: orchestrator for branch impact analysis."""

    def __init__(self, session: Any, graph_builder: Any) -> None:
        self.session = session
        self.graph_builder = graph_builder


class ContractChangeService:
    """Phase 2: classify signature changes as breaking/compatible/deprecated."""

    def __init__(self, symbol_extractor: Any) -> None:
        self.symbol_extractor = symbol_extractor


class DeprecationDetectorService:
    """Phase 2: detect deprecation markers in code/docstrings."""

    def __init__(self) -> None:
        pass


class ExternalAPIChangeDetectorService:
    """Phase 2: detect mutations in external API calls."""

    def __init__(self) -> None:
        pass


class ConfidenceScorerService:
    """Phase 3: multi-factor confidence scoring."""

    def __init__(self) -> None:
        pass


class BugFixDetectorService:
    """Phase 3: detect bug-fix branches via keyword analysis."""

    def __init__(self) -> None:
        pass


class DefectHistoryService:
    """Phase 3: persist and query historical defect data per function."""

    def __init__(self, session: Any) -> None:
        self.session = session


class TestRecommendationService:
    """Phase 3: generate ranked test recommendations."""

    def __init__(
        self,
        confidence_scorer: Any,
        bug_fix_detector: Any,
        defect_history_service: Any,
        impact_analysis_service: Any,
    ) -> None:
        self.confidence_scorer = confidence_scorer
        self.bug_fix_detector = bug_fix_detector
        self.defect_history_service = defect_history_service
        self.impact_analysis_service = impact_analysis_service


class MarkdownExporterService:
    """Phase 3: export recommendations as Markdown."""

    def __init__(self) -> None:
        pass


class EnvironmentComparisonService:
    """Phase 4: compare impact analyses across environments."""

    def __init__(self) -> None:
        pass


class RiskAssessmentScorerService:
    """Phase 4: score risk for environment comparisons."""

    def __init__(self) -> None:
        pass
