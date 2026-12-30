"""Pydantic response models for structured LLM outputs."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


class Analysis(BaseModel):
    score: int = 0
    issues: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)


class JDProfile(BaseModel):
    required_skills: list[str] = Field(default_factory=list)
    nice_to_have: list[str] = Field(default_factory=list)
    business_scene: list[str] = Field(default_factory=list)
    must_have_skills: list[str] = Field(default_factory=list)
    nice_to_have_skills: list[str] = Field(default_factory=list)
    soft_skills: list[str] = Field(default_factory=list)
    business_scenarios: list[str] = Field(default_factory=list)
    min_years_experience: Optional[int] = None
    education_requirements: list[str] = Field(default_factory=list)


class GapReport(BaseModel):
    supported_keywords: list[str] = Field(default_factory=list)
    supported_keyword_evidence: dict[str, str] = Field(default_factory=dict)
    missing_keywords: list[str] = Field(default_factory=list)
    misaligned_emphasis: list[str] = Field(default_factory=list)
    strength_matches: list[str] = Field(default_factory=list)


class JDAnalysis(BaseModel):
    jd_profile: JDProfile = Field(default_factory=JDProfile)
    gap_report: GapReport = Field(default_factory=GapReport)


class ClassifierResult(BaseModel):
    job_function: str = ""
    seniority: str = ""
    tech_tags: list[str] = Field(default_factory=list)


class JdIntakeDecision(BaseModel):
    action: Literal["keep_pending", "resolve"] = "keep_pending"
    reason: str = ""


class DiffItem(BaseModel):
    diff_id: str = ""
    # Resume section this diff belongs to (e.g. "项目经历"); the LLM fills it
    # when it can, otherwise it stays "" (additive, backward-compatible).
    section: str = ""
    type: Literal["modify", "add", "remove"] = "modify"
    original: str = ""
    proposed: str = ""
    reason: str = ""
    confidence: Literal["high", "medium", "low"] = "medium"
    provenance: str = ""
    provenance_quote: str = ""
    source_span: Optional[tuple[int, int]] = None
    provenance_state: Literal[
        "verified",
        "ambiguous",
        "missing",
        "pending_review",
    ] = "pending_review"


class TailoredResume(BaseModel):
    sections: dict[str, str] = Field(default_factory=dict)
    diffs: list[DiffItem] = Field(default_factory=list)
    invalid_diffs: list[DiffItem] = Field(default_factory=list)

    @field_validator("sections", mode="before")
    @classmethod
    def _normalize_section_values(cls, value: object) -> object:
        """Accept nested section values by flattening them into Markdown text.

        LLM JSON responses occasionally nest section content as objects or
        arrays (e.g. ``{"工作经历": {"公司": "…", "职位": "…"}}``); the strict
        ``dict[str, str]`` declaration used to reject those with a confusing
        ``Input should be a valid string`` error. Flattening keeps the content
        and gives callers a single string per section.
        """
        if not isinstance(value, dict):
            return value

        def _flatten(item: object) -> str:
            if isinstance(item, dict):
                return "\n".join(f"{k}: {_flatten(v)}" for k, v in item.items())
            if isinstance(item, list):
                return "\n".join(f"- {_flatten(v)}" for v in item)
            if item is None:
                return ""
            return str(item)

        return {str(key): _flatten(item) for key, item in value.items()}


class EvalScore(BaseModel):
    jd_match_score: int = 0
    improvement: int = 0
    hallucination_detected: bool = False
    hallucination_details: list[str] = Field(default_factory=list)
    hallucinated_diff_ids: list[str] = Field(default_factory=list)
    gap_coverage: float = 0.0


class DirectionComposition(BaseModel):
    """One direction in the JD composition (RA-STRATEGY-1)."""

    direction: str = ""
    weight: Literal["primary", "secondary"] = "primary"
    evidence: list[str] = Field(default_factory=list)


class ProjectCoverageItem(BaseModel):
    """One project-coverage mapping on the recommended master resume."""

    project: str = ""
    direction: str = ""
    reason: str = ""


class ResumeStrategy(BaseModel):
    """Structured LLM output for the resume-strategy stage (RA-STRATEGY-1).

    Fields are fixed by contract; the validator in ``strategy.py`` applies
    the decision rules (vocabulary, verbatim evidence, project/skill sourcing)
    on top of this schema. ``recommended_master_resume_*`` may be empty when
    no suitable master exists - never a fabricated project name.
    """

    complexity: Literal["single", "composite"] = "single"
    direction_composition: list[DirectionComposition] = Field(
        default_factory=list
    )
    recommended_project_count: int = 2
    recommended_master_resume_id: Optional[str] = None
    recommended_master_resume_title: Optional[str] = None
    recommended_master_resume_note: str = ""
    project_coverage: list[ProjectCoverageItem] = Field(default_factory=list)
    intent_line_suggestion: str = ""
    skill_order_suggestion: list[str] = Field(default_factory=list)
    rationale: str = ""
    risks: list[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"] = "low"
    degraded: bool = False


class CaptureField(BaseModel):
    """One parsed capture field with confidence and verbatim evidence."""

    value: str = ""
    confidence: float = 0.0
    evidence: str = ""


class CaptureSignalItem(BaseModel):
    """One responsibility/requirement signal from the captured page."""

    text: str = ""
    confidence: float = 0.0
    evidence: str = ""


class CaptureParse(BaseModel):
    """Structured capture-page extraction (RA-INTAKE-1)."""

    title: CaptureField = Field(default_factory=CaptureField)
    company: CaptureField = Field(default_factory=CaptureField)
    location: CaptureField = Field(default_factory=CaptureField)
    salary_text: CaptureField = Field(default_factory=CaptureField)
    education: CaptureField = Field(default_factory=CaptureField)
    graduation: CaptureField = Field(default_factory=CaptureField)
    responsibilities: list[CaptureSignalItem] = Field(default_factory=list)
    requirements: list[CaptureSignalItem] = Field(default_factory=list)


# Aliases make the registry easy to consume both by domain name and by suffix.
AnalysisModel = Analysis
JDProfileModel = JDProfile
GapReportModel = GapReport
JDAnalysisModel = JDAnalysis
ClassifierResultModel = ClassifierResult
JdIntakeDecisionModel = JdIntakeDecision
DiffItemModel = DiffItem
DirectionCompositionModel = DirectionComposition
ProjectCoverageItemModel = ProjectCoverageItem
ResumeStrategyModel = ResumeStrategy
ResumeStrategySchema = ResumeStrategy
CaptureParseModel = CaptureParse
CaptureParseSchema = CaptureParse
TailoredResumeModel = TailoredResume
EvalScoreModel = EvalScore

AnalysisSchema = Analysis
JDProfileSchema = JDProfile
GapReportSchema = GapReport
JDAnalysisSchema = JDAnalysis
ClassifierResultSchema = ClassifierResult
JdIntakeDecisionSchema = JdIntakeDecision
DiffItemSchema = DiffItem
TailoredResumeSchema = TailoredResume
EvalScoreSchema = EvalScore
