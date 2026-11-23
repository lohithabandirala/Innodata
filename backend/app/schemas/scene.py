"""Validated scene-specification schema.

A SceneSpec fully determines a rendered PCB image. Every coordinate in the spec is in
*board-plane canvas pixels* (before the camera homography). Image-space facts produced by
the renderer live in RenderAnnotations.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

ComponentType = Literal[
    "resistor", "capacitor", "diode", "ic", "connector", "transistor", "smd_inductor"
]
COMPONENT_TYPES: tuple[str, ...] = (
    "resistor", "capacitor", "diode", "ic", "connector", "transistor", "smd_inductor"
)

PHYSICAL_DEFECTS: tuple[str, ...] = (
    "scratch", "damaged_pad", "solder_bridge", "solder_contamination",
    "surface_contamination", "missing_solder", "damaged_component_surface",
)
ASSEMBLY_DEFECTS: tuple[str, ...] = (
    "missing_component", "extra_component", "misplaced_component", "misaligned_component",
    "reversed_polarity", "incorrect_ic_orientation", "rotated_component", "wrong_component",
)
DEFECT_TYPES: tuple[str, ...] = PHYSICAL_DEFECTS + ASSEMBLY_DEFECTS

Point = tuple[float, float]


class PadSpec(BaseModel):
    cx: float
    cy: float
    w: float
    h: float
    rotation: float = 0.0
    shape: Literal["rect", "round"] = "rect"
    solder: Literal["ok", "missing", "paste", "bare"] = "ok"
    damaged: bool = False


class ComponentSpec(BaseModel):
    id: str
    designator: Optional[str] = None          # silkscreen label, e.g. "R3"; None for extra parts
    type: ComponentType
    footprint_type: Optional[ComponentType] = None  # type the footprint/label expects
    footprint_x: Optional[float] = None
    footprint_y: Optional[float] = None
    x: float                                  # body centre
    y: float
    w: float
    h: float
    fp_w: Optional[float] = None              # body size the footprint was designed for
    fp_h: Optional[float] = None
    expected_rotation: float = 0.0            # degrees, clockwise in image space
    actual_rotation: float = 0.0
    polarized: bool = False
    present: bool = True                      # body rendered at all
    on_footprint: bool = True
    pin_count: int = 2
    pads: list[PadSpec] = Field(default_factory=list)
    label_x: Optional[float] = None
    label_y: Optional[float] = None
    label_size: float = 14.0
    color_variant: int = 0
    marking: str = ""
    surface_damage: Optional[list[Point]] = None

    @property
    def expected_orientation(self) -> str:
        return _orient_name(self.expected_rotation)

    @property
    def actual_orientation(self) -> str:
        return _orient_name(self.actual_rotation)


def _orient_name(rot: float) -> str:
    r = round(rot) % 360
    return {0: "0", 90: "90", 180: "180", 270: "270"}.get(r, f"{r}")


class TestPadSpec(BaseModel):
    id: str
    cx: float
    cy: float
    r: float
    damaged: bool = False


class DefectSpec(BaseModel):
    id: str
    category: str
    group: Literal["physical", "assembly"]
    affected_component_ids: list[str] = Field(default_factory=list)
    geometry: dict = Field(default_factory=dict)   # category-specific drawing parameters
    severity: Literal["minor", "moderate", "severe"] = "moderate"
    severity_metric: dict = Field(default_factory=dict)
    description: str = ""

    @field_validator("category")
    @classmethod
    def _cat(cls, v: str) -> str:
        if v not in DEFECT_TYPES:
            raise ValueError(f"unknown defect category {v}")
        return v


class BoardSpec(BaseModel):
    x0: float
    y0: float
    width: float
    height: float
    color_name: str
    color_rgb: tuple[int, int, int]
    silk_rgb: tuple[int, int, int] = (238, 238, 230)
    copper_finish: Literal["hasl", "enig"] = "hasl"
    corner_radius: float = 12.0
    mounting_holes: bool = True


class LightingSpec(BaseModel):
    intensity: float = 1.0           # global multiplier
    direction_deg: float = 135.0     # direction the light comes FROM (image angle)
    gradient: float = 0.15           # strength of spatial falloff
    glare_strength: float = 0.0      # 0..1 specular highlight
    glare_x: float = 0.3             # normalized
    glare_y: float = 0.3
    glare_radius: float = 0.18
    shadow_length: float = 4.0       # px
    color_temp: float = 0.0          # -1 cool .. +1 warm


class CameraSpec(BaseModel):
    rotation_deg: float = 0.0
    scale: float = 1.0
    tx: float = 0.0
    ty: float = 0.0
    perspective: float = 0.0          # max corner jitter as fraction of size
    corner_jitter: list[Point] = Field(default_factory=lambda: [(0, 0)] * 4)


class OccluderSpec(BaseModel):
    kind: Literal["cable", "tool", "finger", "sticker"]
    polygon: list[Point]              # image-space polygon
    color_rgb: tuple[int, int, int]


class QualitySpec(BaseModel):
    blur_sigma: float = 0.0
    noise_std: float = 0.0
    downscale: float = 1.0            # 1 = native, 0.5 = rendered at half then upsampled
    jpeg_quality: Optional[int] = None


class BackgroundSpec(BaseModel):
    kind: Literal["mat", "bench", "dark", "light"] = "mat"
    rgb: tuple[int, int, int] = (40, 60, 70)


class SceneSpec(BaseModel):
    board_id: str
    design_id: str
    variant: str = "base"
    generator_version: str
    seed: int
    canvas_width: int = 1024
    canvas_height: int = 1024
    board: BoardSpec
    components: list[ComponentSpec]
    test_pads: list[TestPadSpec] = Field(default_factory=list)
    traces: list[list[Point]] = Field(default_factory=list)
    defects: list[DefectSpec] = Field(default_factory=list)
    lighting: LightingSpec = Field(default_factory=LightingSpec)
    camera: CameraSpec = Field(default_factory=CameraSpec)
    occluders: list[OccluderSpec] = Field(default_factory=list)
    quality: QualitySpec = Field(default_factory=QualitySpec)
    background: BackgroundSpec = Field(default_factory=BackgroundSpec)
    density: Literal["low", "medium", "high"] = "medium"
    difficulty_target: Literal["easy", "medium", "hard", "expert"] = "medium"

    def component(self, cid: str) -> ComponentSpec:
        for c in self.components:
            if c.id == cid:
                return c
        raise KeyError(cid)


# ---------------------------------------------------------------- render annotations
class ComponentAnnotation(BaseModel):
    id: str
    designator: Optional[str]
    type: str
    footprint_type: Optional[str]
    present: bool
    on_footprint: bool
    polarized: bool
    expected_rotation: float
    actual_rotation: float
    bbox: Optional[list[float]] = None        # image px [x1,y1,x2,y2] of visible body
    full_bbox: Optional[list[float]] = None   # unoccluded body
    centroid: Optional[Point] = None
    area_px: int = 0
    visible_fraction: float = 0.0
    footprint_bbox: Optional[list[float]] = None
    footprint_centroid: Optional[Point] = None
    footprint_visible_fraction: float = 0.0
    label_visible_fraction: float = 0.0
    label_height_px: float = 0.0
    label_bbox: Optional[list[float]] = None
    polarity_vector: Optional[Point] = None   # image-space unit vector body centre -> polarity marker
    mask_value: int = 0                       # value in the instance mask PNG


class DefectAnnotation(BaseModel):
    id: str
    category: str
    group: str
    affected_component_ids: list[str]
    bbox: Optional[list[float]] = None
    centroid: Optional[Point] = None
    area_px: int = 0
    visible_fraction: float = 0.0
    contrast: float = 0.0
    observable: bool = False
    severity: str = "moderate"
    severity_metric: dict = Field(default_factory=dict)
    mask_value: int = 0
    rejection_reason: Optional[str] = None


class RenderAnnotations(BaseModel):
    board_id: str
    width: int
    height: int
    homography: list[list[float]]
    board_polygon: list[Point]
    components: list[ComponentAnnotation]
    defects: list[DefectAnnotation]
    quality_metrics: dict = Field(default_factory=dict)
    renderer: str = "pillow-opencv"
    renderer_settings: dict = Field(default_factory=dict)
