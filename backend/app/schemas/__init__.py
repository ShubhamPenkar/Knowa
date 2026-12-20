"""Pydantic schemas for API request/response validation."""

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


# ============== Semantic Understanding Schemas (Phase 1) ==============

class ColumnSemanticUpdate(BaseModel):
    """User correction for a column's inferred semantic meaning."""
    semantic_type: Literal[
        "id", "numeric_measure", "categorical", "boolean",
        "datetime", "geographic", "text", "unknown",
        "identifier", "entity_id", "measure", "dimension",
        "ordinal", "percentage", "currency", "date",
        "duration", "email", "phone", "target_candidate"
    ] = Field(..., description="Semantic type")
    role: Literal[
        "identifier", "measure", "dimension", "timestamp", "unknown"
    ] = Field(..., description="identifier, measure, dimension, timestamp, unknown")
    business_role: Optional[str] = Field(None, description="Optional business role (e.g., revenue, churn, customer, etc.)")
    notes: Optional[str] = Field(None, description="Optional reasoning for the user correction")


class BatchSemanticUpdate(BaseModel):
    """Batch user corrections for column semantics."""
    corrections: dict[str, ColumnSemanticUpdate] = Field(..., description="Map of column name to correction")


class ColumnSemanticDetail(BaseModel):
    """Detailed column semantic metadata with heuristic score labeling."""
    name: str
    semantic_type: str
    role: str
    business_role: str = "unknown"
    confidence: float = Field(..., description="Rule-based heuristic score in [0.0, 1.0], not a calibrated probability")
    confidence_type: str = Field("heuristic", description="'heuristic' for inferred rules, 'user_assigned' for manual corrections")
    evidence: list[str] = Field(default_factory=list, description="Privacy-hardened pattern explanations without raw values")
    is_user_corrected: bool = False
    physical_type: str = ""
    nullable: bool = False
    missing_ratio: float = 0.0
    unique_ratio: float = 0.0
    cardinality: int = 0
    is_identifier: bool = False
    is_target_candidate: bool = False
    target_recommendation: Optional[dict[str, Any]] = None
    distribution_stats: dict[str, Any] = Field(default_factory=dict)
    quality_issues: list[str] = Field(default_factory=list)


class SemanticProfileDatasetOverview(BaseModel):
    id: Optional[str] = None
    name: str = ""
    row_count: int = 0
    column_count: int = 0
    duplicate_rows_count: int = 0
    duplicate_rows_ratio: float = 0.0
    quality_score: float = 100.0


class SemanticProfileResponse(BaseModel):
    """Structured semantic data understanding profile for a dataset."""
    dataset: SemanticProfileDatasetOverview
    columns: list[dict[str, Any]]
    potential_targets: list[dict[str, Any]] = Field(default_factory=list)
    column_relationships: list[dict[str, Any]] = Field(default_factory=list)
    quality_summary: dict[str, Any] = Field(default_factory=dict)
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    blocking: bool = False
    blocking_issues: list[dict[str, Any]] = Field(default_factory=list)
    excluded_as_id: list[str] = Field(default_factory=list)
    dropped_as_constant: list[str] = Field(default_factory=list)
    recommended_features: list[str] = Field(default_factory=list)
    target_column: Optional[str] = None
    target_positive_label: Optional[str] = None
    present_target_values: Optional[list[str]] = None
    suggested_positive_label: Optional[str] = None
    user_overrides: dict[str, Any] = Field(default_factory=dict)


# ============== Multi-Dataset Intelligence Schemas (Phase 2) ==============

class DatasetGrainResponse(BaseModel):
    """Inferred dataset grain / level-of-detail."""
    dataset_id: str
    dataset_name: str
    grain_type: str = Field(..., description="entity, transaction, event, snapshot, time_series, periodic_aggregate, composite_key, bridge, unknown")
    grain_description: str = Field("", description="Human-readable level-of-detail summary e.g. 1 row per customer")
    primary_key: list[str] = Field(default_factory=list, description="Primary or composite key identifying the grain")
    entity_type: Optional[str] = Field(None, description="Primary business entity represented by dataset grain")
    confidence: float = Field(..., description="Rule-based heuristic score in [0.0, 1.0], not a calibrated probability")
    confidence_type: str = Field("heuristic", description="Explicit confidence type label")
    evidence: list[str] = Field(default_factory=list, description="Pattern evidence establishing dataset grain")
    potential_measures: list[str] = Field(default_factory=list, description="Measures vulnerable to double counting on fan-out")
    entity_identifiers: list[str] = Field(default_factory=list, description="Foreign key links to business entities")
    timestamp_columns: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DatasetRelationshipResponse(BaseModel):
    """Candidate or validated relationship between two datasets."""
    id: str
    source_dataset_id: str
    source_dataset_name: str
    source_column: str
    target_dataset_id: str
    target_dataset_name: str
    target_column: str
    cardinality: str = Field(..., description="one_to_one, one_to_many, many_to_one, many_to_many, unknown")
    source_uniqueness_ratio: float
    target_uniqueness_ratio: float
    containment_ratio: float
    source_unmatched_rate: float = 0.0
    target_unmatched_rate: float = 0.0
    jaccard_similarity: float
    overlapping_values_count: int
    confidence: float = Field(..., description="Rule-based heuristic score in [0.0, 1.0], not a calibrated probability")
    confidence_type: str = Field("heuristic", description="Explicit confidence type label")
    evidence: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    quality_notes: list[str] = Field(default_factory=list)
    validation_status: str = Field(..., description="candidate, needs_review, ambiguous, validated, rejected")
    is_ambiguous: bool = False
    is_valid: bool = Field(True, description="Structural validity of candidate relationship separate from analytical aggregation safety")
    join_safety: str = Field("safe", description="safe, safe_with_aggregation, fanout_risk, many_to_many_risk, insufficient_evidence")
    fan_out_ratio: float = Field(1.0, description="Joined row expansion multiplier")
    double_counting_risk: bool = Field(False, description="Flag indicating potential measure inflation")
    double_counting_measures: list[str] = Field(default_factory=list)
    rejection_reason: Optional[str] = None
    review_reason: Optional[str] = None


class RelationshipDiscoveryRequest(BaseModel):
    """Request parameters for discovering relationships."""
    dataset_ids: Optional[list[str]] = Field(None, description="Subset of dataset IDs to analyze (defaults to all)")
    refresh: bool = Field(False, description="Force re-discovery rather than returning cached candidates")


class RelationshipDiscoveryResponse(BaseModel):
    """Discovered candidate join relationships."""
    relationships: list[DatasetRelationshipResponse]
    total_found: int


class RelationshipValidationRequest(BaseModel):
    """Request to validate a proposed join relationship against actual data."""
    source_dataset_id: str
    source_column: str
    target_dataset_id: str
    target_column: str


class JoinSimulationRequest(BaseModel):
    """Request to perform a non-destructive simulated join between two datasets."""
    source_dataset_id: str
    source_column: str
    target_dataset_id: str
    target_column: str


class JoinSimulationResponse(BaseModel):
    """Results of a non-destructive join simulation."""
    source_column: str
    target_column: str
    rows_before: int
    target_rows_before: int
    rows_after: int
    row_expansion_factor: float
    matched_rows: int
    unmatched_source_rows: int
    unmatched_target_rows: int
    duplicate_key_multiplication: bool
    is_valid: bool
    join_safety: str
    warnings: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)


# ============== Dynamic Product Intelligence Schemas (Phase 3) ==============

class DatasetCoverageItem(BaseModel):
    """Dataset summary within product intelligence overview."""
    dataset_id: str
    dataset_name: str
    row_count: int
    column_count: int
    grain_type: str = "unknown"
    primary_key: list[str] = Field(default_factory=list)
    measures_count: int = 0
    dimensions_count: int = 0
    timestamps_count: int = 0
    readiness_status: str = "ready"
    notes: list[str] = Field(default_factory=list)


class ReadinessSummary(BaseModel):
    """Overall dataset coverage and analysis readiness."""
    total_datasets: int
    ready_datasets: int
    total_rows: int
    dataset_summaries: list[DatasetCoverageItem] = Field(default_factory=list)


class DataDrivenMetricResponse(BaseModel):
    """Computed data-driven metric or breakdown."""
    id: str
    label: str
    category: str = Field(..., description="summary, distribution, trend, breakdown, top_performers, growth, quality, cross_dataset")
    dataset_id: str
    dataset_name: str
    column_name: Optional[str] = None
    secondary_column: Optional[str] = None
    aggregation: str
    status: str = "available"
    reason_unavailable: Optional[str] = None
    value: Optional[Any] = None
    summary_stats: Optional[dict[str, Any]] = None
    time_range: Optional[dict[str, Any]] = None
    grouping: Optional[dict[str, Any]] = None
    evidence: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    description: Optional[str] = Field(None, description="Plain English description of what this metric measures")
    unit: Optional[str] = Field(None, description="Inferred or known unit of measurement (e.g. $, %, count, Hz)")
    semantic_meaning: Optional[str] = Field(None, description="Inferred semantic category or operational context")
    is_business_metric: bool = Field(True, description="True for interpretable business metrics, False for raw technical distributions")


class UnavailableMetricItem(BaseModel):
    """Reason why an expected analytical metric is unsupported."""
    category: str
    label: str
    reason: str


class ExplainableInsightResponse(BaseModel):
    """Explainable business observation backed by metric data."""
    id: str
    title: str
    finding: str
    evidence: list[str] = Field(default_factory=list)
    relevant_entity: Optional[str] = None
    relevant_dimension: Optional[str] = None
    relevant_time_period: Optional[str] = None
    why_it_matters: str
    confidence: float = Field(..., description="Rule-based heuristic score in [0.0, 1.0], not a calibrated probability")
    confidence_type: str = Field("heuristic", description="Explicit confidence type label")
    limitations: list[str] = Field(default_factory=list)
    is_causal_claim: bool = False
    priority_score: Optional[float] = Field(None, description="Internal relevance and evidence priority score")
    source_dataset_name: Optional[str] = Field(None, description="Clean name of dataset providing primary evidence")


class InvestigationOpportunityResponse(BaseModel):
    """Candidate opportunity for further business investigation."""
    id: str
    title: str
    candidate_area: str
    linked_metric_id: str
    linked_insight_id: Optional[str] = None
    evidence: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    uncertainty_notes: list[str] = Field(default_factory=list)
    action_type: str = "investigation_candidate"


class DataQualityWarningResponse(BaseModel):
    """Data quality notice such as missingness or high cardinality."""
    dataset_id: str
    dataset_name: str
    column_name: Optional[str] = None
    warning_type: str
    message: str
    impact: str


class RelationshipSafetyWarningResponse(BaseModel):
    """Safety notice regarding joins, fan-out, or ambiguity."""
    source_dataset_id: str
    target_dataset_id: str
    warning_type: str
    message: str
    risk: str
    affected_measures: list[str] = Field(default_factory=list)


class ProductIntelligenceOverviewResponse(BaseModel):
    """Complete Dynamic Product Intelligence overview."""
    organization_id: str
    readiness: ReadinessSummary
    metrics: list[DataDrivenMetricResponse] = Field(default_factory=list)
    unavailable_metrics: list[UnavailableMetricItem] = Field(default_factory=list)
    insights: list[ExplainableInsightResponse] = Field(default_factory=list)
    opportunities: list[InvestigationOpportunityResponse] = Field(default_factory=list)
    data_quality_warnings: list[DataQualityWarningResponse] = Field(default_factory=list)
    safety_warnings: list[RelationshipSafetyWarningResponse] = Field(default_factory=list)
    relationships: list[DatasetRelationshipResponse] = Field(default_factory=list)


class ProductIntelligenceRequest(BaseModel):
    """Optional parameters for overview query."""
    dataset_ids: Optional[list[str]] = Field(None, description="Subset of dataset IDs to analyze")
    refresh: bool = Field(False, description="Bypass cache and recompute overview")


# =====================================================================
# Phase 3: Dynamic Business Intelligence Schemas
# =====================================================================

class AnalysisOpportunitySchema(BaseModel):
    id: str
    dataset_id: str
    dataset_name: str
    analysis_type: str
    title: str
    description: str
    primary_column: Optional[str] = None
    secondary_column: Optional[str] = None
    relevance_score: float
    evidence_factors: list[str] = Field(default_factory=list)
    grain_safe: bool = True
    pre_aggregation_needed: bool = False
    status: str = "ready"
    reason_unavailable: Optional[str] = None


class AnalysisOpportunitiesResponse(BaseModel):
    dataset_id: str
    dataset_name: str
    total_opportunities: int
    opportunities: list[AnalysisOpportunitySchema] = Field(default_factory=list)


class AnalysisExecutionRequest(BaseModel):
    opportunity_ids: Optional[list[str]] = Field(None, description="Specific opportunity IDs to execute")
    top_n: int = Field(5, description="Number of top opportunities to execute if IDs not provided")
    refresh: bool = Field(False, description="Bypass cache and force recomputation")


class ExecutedAnalysisResultSchema(BaseModel):
    opportunity_id: str
    analysis_type: str
    title: str
    status: str
    summary_stats: dict[str, Any] = Field(default_factory=dict)
    visualization_data: dict[str, Any] = Field(default_factory=dict)
    evidence: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DynamicInsightSchema(BaseModel):
    id: str
    title: str
    category: str
    severity: str
    metric: Optional[str] = None
    value: Optional[float] = None
    baseline: Optional[float] = None
    change: Optional[float] = None
    confidence: float
    affected_segment: Optional[str] = None
    dataset_context: Optional[str] = None
    evidence: list[str] = Field(default_factory=list)
    why_it_matters: str
    limitations: list[str] = Field(default_factory=list)
    recommended_next_analysis: Optional[str] = None
    is_causal_claim: bool = False


class DynamicIntelligenceResponse(BaseModel):
    dataset_id: str
    dataset_name: str
    opportunities_count: int
    analyses_executed_count: int
    top_insights: list[DynamicInsightSchema] = Field(default_factory=list)
    all_insights: list[DynamicInsightSchema] = Field(default_factory=list)
    executed_analyses: list[ExecutedAnalysisResultSchema] = Field(default_factory=list)
    opportunities: list[AnalysisOpportunitySchema] = Field(default_factory=list)
    generated_at: str


class InsightDetailResponse(BaseModel):
    insight: DynamicInsightSchema
    finding: str
    metric_calculation: str
    data_used: str
    relevant_dimensions: list[str] = Field(default_factory=list)
    statistical_evidence: list[str] = Field(default_factory=list)
    confidence: float
    limitations: list[str] = Field(default_factory=list)
