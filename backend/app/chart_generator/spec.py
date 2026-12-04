"""Pydantic schemas for chart specifications (the single source of truth) and render annotations."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

CHART_TYPES = ("bar", "line", "pie")
CHART_GENERATOR_VERSION = "1.0.0"

# Named, visually distinct colours (matplotlib tab10). Names are used in legend questions.
NAMED_COLORS: dict[str, str] = {
    "blue": "#1f77b4", "orange": "#ff7f0e", "green": "#2ca02c", "red": "#d62728", "purple": "#9467bd",
    "brown": "#8c564b", "pink": "#e377c2", "gray": "#7f7f7f", "olive": "#bcbd22", "cyan": "#17becf",
}


class ChartSeries(BaseModel):
    name: str
    values: list[float]
    color: str                       # hex
    color_name: str                  # key of NAMED_COLORS


class ChartQuality(BaseModel):
    noise_std: float = 0.0           # gaussian pixel noise (0-255 scale)
    blur_sigma: float = 0.0
    jpeg_quality: Optional[int] = None   # None = lossless
    downscale: float = 1.0           # <1: downsample then upsample back to the same size


class ChartSpec(BaseModel):
    chart_id: str
    design_id: str
    seed: int
    variant: str = "base"
    generator_version: str = CHART_GENERATOR_VERSION
    chart_type: Literal["bar", "line", "pie"]
    orientation: Literal["vertical", "horizontal"] = "vertical"   # bar only
    grouped: bool = False                                          # bar only: >1 series side by side
    title: str
    x_label: str = ""               # category-axis label (x for vertical bars/lines)
    y_label: str = ""               # value-axis label
    unit: str = ""
    categories: list[str]            # bar categories / line x values / pie slice labels
    series: list[ChartSeries]
    axis_min: float = 0.0
    axis_max: float = 100.0
    show_grid: bool = True
    show_value_labels: bool = False
    label_rotation: int = 0
    show_legend: bool = False
    value_decimals: int = 0
    width: int = 800
    height: int = 600
    dpi: int = 100
    quality: ChartQuality = Field(default_factory=ChartQuality)
    difficulty_target: str = "medium"

    def series_by_name(self, name: str) -> ChartSeries:
        for s in self.series:
            if s.name == name:
                return s
        raise KeyError(name)


class ChartElement(BaseModel):
    id: str
    kind: Literal["bar", "point", "slice"]
    series: str
    category: str
    value: float
    bbox: Optional[list[float]] = None   # pixel [x1, y1, x2, y2], origin top-left
    center: Optional[list[float]] = None


class TextElement(BaseModel):
    role: str                        # title | xtick | ytick | legend | value_label | xlabel | ylabel | slice_label
    text: str
    bbox: Optional[list[float]] = None
    visible: bool = True             # inside canvas and not overlapping a sibling label


class ChartAnnotations(BaseModel):
    chart_id: str
    width: int
    height: int
    plot_bbox: Optional[list[float]] = None
    elements: list[ChartElement] = Field(default_factory=list)
    texts: list[TextElement] = Field(default_factory=list)
    label_visible: dict[str, bool] = Field(default_factory=dict)     # category label -> readable
    legend_visible: dict[str, bool] = Field(default_factory=dict)    # series name -> legend entry readable
    legend_bbox: Optional[list[float]] = None
    occluded_elements: list[str] = Field(default_factory=list)       # element ids overlapped by the legend box
    quality_metrics: dict = Field(default_factory=dict)
