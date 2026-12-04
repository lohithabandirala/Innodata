from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.scene import DEFECT_TYPES


class SplitConfig(BaseModel):
    train: float = 0.6
    validation: float = 0.2
    test: float = 0.2

    @model_validator(mode="after")
    def _sum(self):
        s = self.train + self.validation + self.test
        if abs(s - 1.0) > 1e-6:
            raise ValueError("split proportions must sum to 1")
        return self


CHART_TYPES = ("bar", "line", "pie")


class ChartGenConfig(BaseModel):
    """Chart-understanding image family (domain "chart"). See docs/CHARTS.md and config/charts.yaml."""
    image_count: int = Field(20, ge=1, le=5000)        # used when domain == "both" (domain == "chart" uses image_count)
    chart_types: list[str] = Field(default_factory=lambda: list(CHART_TYPES))
    robustness_sets: int = Field(1, ge=0, le=50)       # each = 1 clean chart rendered under 5 conditions
    questions_per_image: Optional[int] = Field(None, ge=1, le=20)   # default: the dataset's questions_per_image
    templates: Optional[list[str]] = None

    @field_validator("chart_types")
    @classmethod
    def _ct(cls, v):
        bad = [c for c in v if c not in CHART_TYPES]
        if bad or not v:
            raise ValueError(f"chart_types must be a non-empty subset of {CHART_TYPES}")
        return v


class GenerationConfig(BaseModel):
    name: str = "demo"
    domain: Literal["pcb", "chart", "both"] = "pcb"     # which image families the dataset contains
    image_count: int = Field(50, ge=1, le=5000)
    questions_per_image: int = Field(4, ge=1, le=20)
    seed: int = 2026
    defect_types: list[str] = Field(default_factory=lambda: list(DEFECT_TYPES))
    defect_rate: float = Field(0.75, ge=0, le=1)          # fraction of base boards that are defective
    max_defects_per_board: int = Field(4, ge=1, le=10)
    component_density: Literal["auto", "low", "medium", "high"] = "auto"
    difficulty_distribution: dict[str, float] = Field(
        default_factory=lambda: {"easy": 0.25, "medium": 0.35, "hard": 0.25, "expert": 0.15})
    renderer: Literal["pillow", "blender"] = "pillow"
    resolution: int = Field(1024, ge=512, le=2048)
    perturbation_level: float = Field(0.5, ge=0, le=1)   # 0.5 = default strength
    splits: SplitConfig = Field(default_factory=SplitConfig)
    counterfactual_pairs: int = Field(4, ge=0, le=200)
    robustness_boards: int = Field(1, ge=0, le=50)
    capabilities: Optional[list[str]] = None
    min_visible_fraction: float = Field(0.70, ge=0.3, le=1.0)
    chart: ChartGenConfig = Field(default_factory=ChartGenConfig)

    @property
    def n_charts(self) -> int:
        return 0 if self.domain == "pcb" else (self.image_count if self.domain == "chart" else self.chart.image_count)

    @field_validator("defect_types")
    @classmethod
    def _dt(cls, v):
        bad = [d for d in v if d not in DEFECT_TYPES]
        if bad:
            raise ValueError(f"unknown defect types: {bad}")
        return v

    @field_validator("difficulty_distribution")
    @classmethod
    def _dd(cls, v):
        if not v or any(k not in ("easy", "medium", "hard", "expert") for k in v) or sum(v.values()) <= 0:
            raise ValueError("difficulty_distribution keys must be easy/medium/hard/expert with positive total")
        return v

    @model_validator(mode="after")
    def _budget(self):
        n_ch = self.n_charts
        if n_ch and n_ch < 5 * self.chart.robustness_sets + 1:
            self.chart.robustness_sets = max(0, (n_ch - 1) // 6)
        if self.domain == "chart":
            return self
        if self.image_count < 2 * self.counterfactual_pairs + 8 * self.robustness_boards + 1:
            # shrink special sets for tiny datasets rather than failing
            self.robustness_boards = 0 if self.image_count < 12 else min(self.robustness_boards, (self.image_count - 1) // 10)
            self.counterfactual_pairs = min(self.counterfactual_pairs, max(0, (self.image_count - 1 - 8 * self.robustness_boards) // 3))
        return self
