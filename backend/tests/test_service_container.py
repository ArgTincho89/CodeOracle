from __future__ import annotations

import pytest

from app.services.async_job_queue_service import AsyncJobQueue
from app.services.bfs_traversal_engine_service import BFSTraversalEngine
from app.services.bug_fix_detector_service import BugFixDetector
from app.services.cache_manager_service import CacheManager
from app.services.confidence_scorer_service import ConfidenceScorer
from app.services.contract_change_classifier_service import ContractChangeClassifier
from app.services.defect_history_service import DefectHistoryService
from app.services.deprecation_detector_service import DeprecationDetector
from app.services.environment_comparison_service import EnvironmentComparisonService
from app.services.external_api_change_detector_service import ExternalAPIChangeDetector
from app.services.git_differ_service import GitDifferService
from app.services.graph_builder import GraphBuilder
from app.services.impact_analysis_service import ImpactAnalysisService
from app.services.markdown_exporter_service import MarkdownExporter
from app.services.risk_assessment_scorer_service import RiskAssessmentScorer
from app.services.symbol_change_detector_service import SymbolChangeDetector
from app.services.symbol_extractor_service import SymbolExtractorService
from app.services.test_recommendation_engine_service import TestRecommendationEngine
from app.services.service_container import ServiceContainer

EXPECTED_SERVICES = [
    "GitDifferService",
    "SymbolExtractorService",
    "SymbolChangeDetector",
    "BFSTraversalEngine",
    "CacheManager",
    "AsyncJobQueue",
    "ImpactAnalysisService",
    "ContractChangeService",
    "DeprecationDetectorService",
    "ExternalAPIChangeDetectorService",
    "ConfidenceScorerService",
    "BugFixDetectorService",
    "DefectHistoryService",
    "TestRecommendationService",
    "MarkdownExporterService",
    "EnvironmentComparisonService",
    "RiskAssessmentScorerService",
]


@pytest.fixture
def service_container(sqlite_session_factory) -> ServiceContainer:
    return ServiceContainer(sqlite_session_factory, GraphBuilder())


def test_register_all_services_registers_every_phase(service_container: ServiceContainer) -> None:
    service_container.register_all_services()
    registered = set(service_container.list_services())
    assert set(EXPECTED_SERVICES) == registered


def test_get_service_returns_defined_instances(service_container: ServiceContainer) -> None:
    service_container.register_all_services()

    impact = service_container.get_service("ImpactAnalysisService")
    assert isinstance(impact, ImpactAnalysisService)

    git_differ = service_container.get_service("GitDifferService")
    assert isinstance(git_differ, GitDifferService)

    symbol_extractor = service_container.get_service("SymbolExtractorService")
    assert isinstance(symbol_extractor, SymbolExtractorService)

    change_detector = service_container.get_service("SymbolChangeDetector")
    assert isinstance(change_detector, SymbolChangeDetector)
    assert change_detector.symbol_extractor is symbol_extractor

    bfs = service_container.get_service("BFSTraversalEngine")
    assert isinstance(bfs, BFSTraversalEngine)

    cache = service_container.get_service("CacheManager")
    assert isinstance(cache, CacheManager)

    async_queue = service_container.get_service("AsyncJobQueue")
    assert isinstance(async_queue, AsyncJobQueue)

    contract = service_container.get_service("ContractChangeService")
    assert isinstance(contract, ContractChangeClassifier)

    deprecation = service_container.get_service("DeprecationDetectorService")
    assert isinstance(deprecation, DeprecationDetector)

    external = service_container.get_service("ExternalAPIChangeDetectorService")
    assert isinstance(external, ExternalAPIChangeDetector)

    confidence = service_container.get_service("ConfidenceScorerService")
    assert isinstance(confidence, ConfidenceScorer)

    bug_fix = service_container.get_service("BugFixDetectorService")
    assert isinstance(bug_fix, BugFixDetector)

    defect_history = service_container.get_service("DefectHistoryService")
    assert isinstance(defect_history, DefectHistoryService)

    recommendations = service_container.get_service("TestRecommendationService")
    assert isinstance(recommendations, TestRecommendationEngine)

    markdown = service_container.get_service("MarkdownExporterService")
    assert isinstance(markdown, MarkdownExporter)

    env_comparison = service_container.get_service("EnvironmentComparisonService")
    assert isinstance(env_comparison, EnvironmentComparisonService)

    risk_scorer = service_container.get_service("RiskAssessmentScorerService")
    assert isinstance(risk_scorer, RiskAssessmentScorer)


def test_services_are_singletons(service_container: ServiceContainer) -> None:
    service_container.register_all_services()

    first = service_container.get_service("ImpactAnalysisService")
    second = service_container.get_service("ImpactAnalysisService")
    assert first is second

    first_cache = service_container.get_service("CacheManager")
    second_cache = service_container.get_service("CacheManager")
    assert first_cache is second_cache


def test_get_service_lazily_instantiates(service_container: ServiceContainer) -> None:
    service_container.register_all_services()
    assert "ImpactAnalysisService" not in service_container._services
    service_container.get_service("ImpactAnalysisService")
    assert "ImpactAnalysisService" in service_container._services


def test_get_service_raises_for_unregistered_service(service_container: ServiceContainer) -> None:
    service_container.register_all_services()
    with pytest.raises(KeyError, match=r"Service 'NoSuchService' is not registered"):
        service_container.get_service("NoSuchService")


def test_phase_registration_methods(service_container: ServiceContainer) -> None:
    service_container.register_phase_1_services()
    phase_1 = {"GitDifferService", "SymbolExtractorService", "SymbolChangeDetector", "BFSTraversalEngine", "CacheManager", "AsyncJobQueue", "ImpactAnalysisService"}
    assert phase_1.issubset(set(service_container.list_services()))

    service_container.register_phase_2_services()
    phase_2 = {"ContractChangeService", "DeprecationDetectorService", "ExternalAPIChangeDetectorService"}
    assert phase_2.issubset(set(service_container.list_services()))

    service_container.register_phase_3_services()
    phase_3 = {
        "ConfidenceScorerService",
        "BugFixDetectorService",
        "DefectHistoryService",
        "TestRecommendationService",
        "MarkdownExporterService",
    }
    assert phase_3.issubset(set(service_container.list_services()))

    service_container.register_phase_4_services()
    phase_4 = {"EnvironmentComparisonService", "RiskAssessmentScorerService"}
    assert phase_4.issubset(set(service_container.list_services()))


def test_dependency_injection_wiring(service_container: ServiceContainer) -> None:
    """Services depending on others resolve to the shared singletons."""
    service_container.register_all_services()

    contract = service_container.get_service("ContractChangeService")
    symbol_extractor = service_container.get_service("SymbolExtractorService")
    assert contract.symbol_extractor is symbol_extractor

    recommendations = service_container.get_service("TestRecommendationService")
    assert recommendations.confidence_scorer is service_container.get_service("ConfidenceScorerService")
    assert recommendations.bug_fix_detector is service_container.get_service("BugFixDetectorService")
    assert recommendations.defect_history_service is service_container.get_service("DefectHistoryService")
    assert recommendations.impact_analysis_service is service_container.get_service("ImpactAnalysisService")

    impact = service_container.get_service("ImpactAnalysisService")
    assert impact.graph_builder is service_container.graph_builder
