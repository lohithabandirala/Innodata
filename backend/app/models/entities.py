"""SQLAlchemy ORM entities.

Reference answers live in their own table (`reference_answers`) and are never joined into any
model-visible payload. Image/mask files live on disk; rows store relative paths only.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


class Dataset(Base):
    __tablename__ = "datasets"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    version: Mapped[str] = mapped_column(String(32), default="1")
    generator_version: Mapped[str] = mapped_column(String(32))
    question_template_version: Mapped[str] = mapped_column(String(32))
    annotation_version: Mapped[str] = mapped_column(String(32))
    seed: Mapped[int] = mapped_column(Integer)
    renderer: Mapped[str] = mapped_column(String(64))
    config: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(24), default="pending")  # pending|running|completed|failed
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    kind: Mapped[str] = mapped_column(String(24), default="synthetic")  # synthetic | real_transfer
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    samples: Mapped[list["ImageSample"]] = relationship(back_populates="dataset", cascade="all, delete-orphan")


class ImageSample(Base):
    __tablename__ = "image_samples"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    board_id: Mapped[str] = mapped_column(String(64), index=True)
    design_id: Mapped[str] = mapped_column(String(64), index=True)
    group_id: Mapped[str] = mapped_column(String(64), index=True)   # leakage group (design + its variants)
    variant: Mapped[str] = mapped_column(String(48), default="base")
    domain: Mapped[str] = mapped_column(String(16), default="pcb", server_default="pcb", index=True)   # pcb | chart
    split: Mapped[str] = mapped_column(String(16), index=True)
    seed: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    image_path: Mapped[str] = mapped_column(String(400))
    instance_mask_path: Mapped[str | None] = mapped_column(String(400), nullable=True)
    defect_mask_path: Mapped[str | None] = mapped_column(String(400), nullable=True)
    checksum: Mapped[str] = mapped_column(String(64))
    is_defective: Mapped[bool] = mapped_column(Boolean, default=False)
    defect_categories: Mapped[list] = mapped_column(JSON, default=list)
    difficulty: Mapped[str] = mapped_column(String(16), index=True)
    visual_difficulty: Mapped[float] = mapped_column(Float, default=0.0)
    quality_metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    pair_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)   # counterfactual / robustness link
    pair_role: Mapped[str | None] = mapped_column(String(48), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    dataset: Mapped[Dataset] = relationship(back_populates="samples")
    scene: Mapped["SceneSpecification"] = relationship(back_populates="sample", cascade="all, delete-orphan", uselist=False)
    components: Mapped[list["ComponentAnnotationRow"]] = relationship(cascade="all, delete-orphan")
    defects: Mapped[list["DefectAnnotationRow"]] = relationship(cascade="all, delete-orphan")
    questions: Mapped[list["Question"]] = relationship(back_populates="sample", cascade="all, delete-orphan")


class SceneSpecification(Base):
    __tablename__ = "scene_specifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sample_id: Mapped[str] = mapped_column(ForeignKey("image_samples.id", ondelete="CASCADE"), unique=True)
    spec: Mapped[dict] = mapped_column(JSON)
    render_annotations: Mapped[dict] = mapped_column(JSON)
    sample: Mapped[ImageSample] = relationship(back_populates="scene")


class ComponentAnnotationRow(Base):
    __tablename__ = "component_annotations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sample_id: Mapped[str] = mapped_column(ForeignKey("image_samples.id", ondelete="CASCADE"), index=True)
    instance_id: Mapped[str] = mapped_column(String(16))
    designator: Mapped[str | None] = mapped_column(String(16), nullable=True)
    category: Mapped[str] = mapped_column(String(32), index=True)
    bbox: Mapped[list | None] = mapped_column(JSON, nullable=True)
    rotation: Mapped[float] = mapped_column(Float)
    expected_orientation: Mapped[float] = mapped_column(Float)
    actual_orientation: Mapped[float] = mapped_column(Float)
    visible_fraction: Mapped[float] = mapped_column(Float)
    present: Mapped[bool] = mapped_column(Boolean)
    mask_value: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("sample_id", "instance_id"),)


class DefectAnnotationRow(Base):
    __tablename__ = "defect_annotations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sample_id: Mapped[str] = mapped_column(ForeignKey("image_samples.id", ondelete="CASCADE"), index=True)
    defect_id: Mapped[str] = mapped_column(String(16))
    category: Mapped[str] = mapped_column(String(48), index=True)
    group: Mapped[str] = mapped_column(String(16))
    affected_component_ids: Mapped[list] = mapped_column(JSON, default=list)
    bbox: Mapped[list | None] = mapped_column(JSON, nullable=True)
    severity: Mapped[str] = mapped_column(String(16))
    observable: Mapped[bool] = mapped_column(Boolean)
    visible_fraction: Mapped[float] = mapped_column(Float)
    rejection_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mask_value: Mapped[int] = mapped_column(Integer)


class Question(Base):
    """Model-visible question fields only. The gold answer is in ReferenceAnswer."""
    __tablename__ = "questions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    sample_id: Mapped[str] = mapped_column(ForeignKey("image_samples.id", ondelete="CASCADE"), index=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    template_id: Mapped[str] = mapped_column(String(48), index=True)
    template_version: Mapped[str] = mapped_column(String(16))
    capability: Mapped[str] = mapped_column(String(48), index=True)
    difficulty: Mapped[str] = mapped_column(String(16), index=True)
    difficulty_score: Mapped[float] = mapped_column(Float)
    question_text: Mapped[str] = mapped_column(Text)
    answer_type: Mapped[str] = mapped_column(String(16))
    options: Mapped[list | None] = mapped_column(JSON, nullable=True)
    answer_schema: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    evaluation_method: Mapped[str] = mapped_column(String(24))
    reasoning_steps: Mapped[int] = mapped_column(Integer, default=1)
    split: Mapped[str] = mapped_column(String(16), index=True)
    set_kind: Mapped[str] = mapped_column(String(24), default="standard")  # standard|counterfactual|robustness
    pair_key: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    sample: Mapped[ImageSample] = relationship(back_populates="questions")
    reference: Mapped["ReferenceAnswer"] = relationship(cascade="all, delete-orphan", uselist=False)
    reviews: Mapped[list["HumanReview"]] = relationship(cascade="all, delete-orphan")


class ReferenceAnswer(Base):
    """Protected ground truth. Never serialised into prompts or model payloads."""
    __tablename__ = "reference_answers"
    question_id: Mapped[str] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True)
    gold_answer: Mapped[object] = mapped_column(JSON)
    evidence_instances: Mapped[list] = mapped_column(JSON, default=list)
    evidence_bbox: Mapped[list | None] = mapped_column(JSON, nullable=True)
    tags: Mapped[dict] = mapped_column(JSON, default=dict)
    derivation: Mapped[str] = mapped_column(String(64), default="ground_truth_engine")


class ModelConfiguration(Base):
    __tablename__ = "model_configurations"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)    # e.g. "openai:gpt-4o"
    provider: Mapped[str] = mapped_column(String(32), index=True)
    model_id: Mapped[str] = mapped_column(String(128))
    display_name: Mapped[str] = mapped_column(String(128))
    base_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    api_key_env: Mapped[str | None] = mapped_column(String(64), nullable=True)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), index=True)
    model_ids: Mapped[list] = mapped_column(JSON)
    settings: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(24), default="queued")  # queued|running|completed|failed|cancelled
    total: Mapped[int] = mapped_column(Integer, default=0)
    processed: Mapped[int] = mapped_column(Integer, default=0)
    correct: Mapped[int] = mapped_column(Integer, default=0)
    incorrect: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    versions: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    responses: Mapped[list["ModelResponse"]] = relationship(back_populates="run", cascade="all, delete-orphan")
    scores: Mapped[list["EvaluationScore"]] = relationship(cascade="all, delete-orphan")


class ModelResponse(Base):
    __tablename__ = "model_responses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("evaluation_runs.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[str] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    model_config_id: Mapped[str] = mapped_column(String(96), index=True)
    repeat_index: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(24))   # ok|invalid_format|refusal|api_error|timeout
    raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    parsed_answer: Mapped[object | None] = mapped_column(JSON, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    evidence_bbox: Mapped[list | None] = mapped_column(JSON, nullable=True)
    evidence_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_correct: Mapped[bool] = mapped_column(Boolean, default=False)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    abs_error: Mapped[float | None] = mapped_column(Float, nullable=True)
    iou: Mapped[float | None] = mapped_column(Float, nullable=True)
    failure_category: Mapped[str | None] = mapped_column(String(48), nullable=True, index=True)
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    provider_settings: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    run: Mapped[EvaluationRun] = relationship(back_populates="responses")
    __table_args__ = (UniqueConstraint("run_id", "question_id", "model_config_id", "repeat_index", name="uq_response"),
                      Index("ix_resp_run_model", "run_id", "model_config_id"))


class EvaluationScore(Base):
    __tablename__ = "evaluation_scores"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("evaluation_runs.id", ondelete="CASCADE"), index=True)
    model_config_id: Mapped[str] = mapped_column(String(96), index=True)
    scope: Mapped[str] = mapped_column(String(48))      # overall | capability:<name> | robustness | calibration | counterfactual
    metrics: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ExperimentReport(Base):
    __tablename__ = "experiment_reports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("evaluation_runs.id", ondelete="CASCADE"), index=True)
    markdown: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class HumanReview(Base):
    __tablename__ = "human_reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    question_id: Mapped[str] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    reviewer: Mapped[str] = mapped_column(String(64))
    verdict: Mapped[str] = mapped_column(String(16))     # ok | flagged
    flags: Mapped[list] = mapped_column(JSON, default=list)
    reviewer_answer: Mapped[object | None] = mapped_column(JSON, nullable=True)
    agrees_with_gold: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
