from app.synthetic_generator.renderers.blender_renderer import BlenderRenderer, RendererUnavailable, blender_available
from app.synthetic_generator.renderers.pil_renderer import PillowRenderer


def get_renderer(name: str, thresholds: dict | None = None):
    if name == "pillow":
        return PillowRenderer(thresholds)
    if name == "blender":
        return BlenderRenderer(thresholds)
    raise ValueError(f"unknown renderer {name}")


def renderer_status() -> dict:
    return {"pillow": {"available": True, "description": "Deterministic Pillow/OpenCV technical renderer"},
            "blender": {"available": blender_available(), "description": "Optional BlenderProc photorealistic backend"}}
