"""QA Oracle dependency-injection container.

The ``ServiceContainer`` wires together all Phase 1-4 services and exposes them
through a lazy, singleton registry.  It is created at application startup and
stored in ``app.state.service_container``.
"""

from __future__ import annotations

from typing import Any, Callable

from sqlalchemy.orm import Session, sessionmaker

from app.services.async_job_queue_service import AsyncJobQueue
from app.services.bfs_traversal_engine_service import BFSTraversalEngine
from app.services.bug_fix_detector_service import BugFixDetector
from app.services.cache_manager_service import CacheManager
from app.services.confidence_scorer_service import ConfidenceScorer
from app.services.contract_change_classifier_service import ContractChangeClassifier
from app.services.defect_history_service import DefectHistoryService
from app.services.deprecation_detector_service import DeprecationDetector
from app.services.external_api_change_detector_service import ExternalAPIChangeDetector
from app.services.git_differ_service import GitDifferService
from app.services.graph_builder import GraphBuilder
from app.services.impact_analysis_service import ImpactAnalysisService
from app.services.environment_comparison_service import EnvironmentComparisonService
from app.services.markdown_exporter_service import MarkdownExporter
from app.services.project_registry import ProjectRegistry
from app.services.risk_assessment_scorer_service import RiskAssessmentScorer
from app.services.symbol_change_detector_service import SymbolChangeDetector
from app.services.symbol_extractor_service import SymbolExtractorService
from app.services.test_recommendation_engine_service import TestRecommendationEngine


class ServiceContainer:
    """Lazy DI container for QA Oracle services.

    Parameters
    ----------
    session:
        A SQLAlchemy ``Session`` instance or a ``sessionmaker`` used to create
        one.  Passing a session factory is preferred for long-lived containers
        because services that need persistence can request fresh sessions.
    graph_builder:
        The shared ``GraphBuilder`` instance used to traverse dependency graphs.
    """

    def __init__(
        self,
        session: Session | sessionmaker[Any],
        graph_builder: GraphBuilder,
        project_registry: ProjectRegistry | None = None,
    ) -> None:
        self._session_factory: Callable[[], Session] = (
            session if callable(session) else lambda: session
        )
        self.session = self._session_factory()
        self.graph_builder = graph_builder
        self.project_registry = project_registry
        self._services: dict[str, Any] = {}
        self._factories: dict[str, Callable[[], Any]] = {}

    def register_service(self, service_name: str, factory: Callable[[], Any]) -> None:
        """Register a service factory under ``service_name``.

        The factory is not invoked until the first call to ``get_service``.
        """
        self._factories[service_name] = factory

    def get_service(self, service_name: str) -> Any:
        """Return the registered service instance, creating it if necessary.

        Services are cached as singletons inside this container.
        """
        if service_name not in self._services:
            factory = self._factories.get(service_name)
            if factory is None:
                raise KeyError(f"Service '{service_name}' is not registered")
            self._services[service_name] = factory()
        return self._services[service_name]

    def _maybe(self, service_name: str) -> Any:
        """Return the service if registered, else ``None`` (for optional deps)."""
        return self.get_service(service_name) if service_name in self._factories else None

    def register_phase_1_services(self) -> None:
        """Register the real Phase 1 services: GitDiffer, SymbolExtractor,
        SymbolChangeDetector, BFS, CacheManager, AsyncJobQueue, ImpactAnalysis."""
        self.register_service("GitDifferService", lambda: GitDifferService(self.project_registry))
        self.register_service("SymbolExtractorService", lambda: SymbolExtractorService())
        self.register_service(
            "SymbolChangeDetector",
            lambda: SymbolChangeDetector(self.get_service("SymbolExtractorService")),
        )
        self.register_service("BFSTraversalEngine", lambda: BFSTraversalEngine(self.graph_builder))
        self.register_service("CacheManager", lambda: CacheManager(self.session))
        self.register_service(
            "AsyncJobQueue", lambda: AsyncJobQueue(self._session_factory)
        )
        self.register_service(
            "ImpactAnalysisService",
            lambda: ImpactAnalysisService(
                self.session,
                self.graph_builder,
                git_differ=self.get_service("GitDifferService"),
                symbol_extractor=self.get_service("SymbolExtractorService"),
                change_detector=self.get_service("SymbolChangeDetector"),
                bfs_engine=self.get_service("BFSTraversalEngine"),
                cache_manager=self.get_service("CacheManager"),
                async_queue=self.get_service("AsyncJobQueue"),
                contract_classifier=self._maybe("ContractChangeService"),
                deprecation_detector=self._maybe("DeprecationDetectorService"),
                external_api_detector=self._maybe("ExternalAPIChangeDetectorService"),
            ),
        )

    def register_phase_2_services(self) -> None:
        """Register the real Phase 2 services: ContractChangeClassifier,
        DeprecationDetector, ExternalAPIChangeDetector."""
        self.register_service(
            "ContractChangeService",
            lambda: ContractChangeClassifier(self.get_service("SymbolExtractorService")),
        )
        self.register_service("DeprecationDetectorService", lambda: DeprecationDetector())
        self.register_service(
            "ExternalAPIChangeDetectorService",
            lambda: ExternalAPIChangeDetector(),
        )

    def register_phase_3_services(self) -> None:
        """Register the real Phase 3 services: ConfidenceScorer, BugFixDetector,
        DefectHistoryService, TestRecommendationEngine, MarkdownExporter."""
        self.register_service("ConfidenceScorerService", lambda: ConfidenceScorer())
        self.register_service("BugFixDetectorService", lambda: BugFixDetector())
        self.register_service("DefectHistoryService", lambda: DefectHistoryService(self.session))
        self.register_service(
            "TestRecommendationService",
            lambda: TestRecommendationEngine(
                self.get_service("ConfidenceScorerService"),
                self.get_service("BugFixDetectorService"),
                self.get_service("DefectHistoryService"),
                self.get_service("ImpactAnalysisService"),
            ),
        )
        self.register_service("MarkdownExporterService", lambda: MarkdownExporter())

    def register_phase_4_services(self) -> None:
        """Register the real Phase 4 services: RiskAssessmentScorer and
        EnvironmentComparisonService."""
        self.register_service("RiskAssessmentScorerService", lambda: RiskAssessmentScorer())
        self.register_service(
            "EnvironmentComparisonService",
            lambda: EnvironmentComparisonService(
                self.get_service("ImpactAnalysisService"),
                self.get_service("TestRecommendationService"),
                self.project_registry,
                self.get_service("RiskAssessmentScorerService"),
            ),
        )

    def register_all_services(self) -> None:
        """Register every QA Oracle service in dependency order."""
        self.register_phase_1_services()
        self.register_phase_2_services()
        self.register_phase_3_services()
        self.register_phase_4_services()

    def list_services(self) -> list[str]:
        """Return the names of all registered services."""
        return list(self._factories.keys())
