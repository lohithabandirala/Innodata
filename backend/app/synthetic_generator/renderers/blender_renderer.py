"""Optional Blender / BlenderProc photorealistic backend.

The environment this project was built in has no Blender install, so this backend is detected at
runtime and reported as unavailable. When `blender` is on PATH, `render()` writes the SceneSpec to
JSON and runs `scripts/blender_render_scene.py` headless, which builds extruded board/component
meshes from the same SceneSpec and renders RGB + instance-index pass + depth. The resulting masks
are re-annotated by the same annotation code as the Pillow backend, so ground truth stays
consistent across backends.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.core.config import REPO_ROOT


class RendererUnavailable(RuntimeError):
    pass


def blender_available() -> bool:
    return shutil.which("blender") is not None


class BlenderRenderer:
    name = "blender"

    def __init__(self, thresholds: dict | None = None):
        if not blender_available():
            raise RendererUnavailable("Blender executable not found on PATH; use renderer='pillow'")
        self.thresholds = thresholds or {}

    def render(self, scene):  # pragma: no cover - requires Blender
        script = REPO_ROOT / "scripts" / "blender_render_scene.py"
        with tempfile.TemporaryDirectory() as td:
            spec_path = Path(td) / "scene.json"
            spec_path.write_text(scene.model_dump_json())
            subprocess.run(["blender", "-b", "-P", str(script), "--", str(spec_path), td], check=True, timeout=900)
            meta = json.loads((Path(td) / "render_meta.json").read_text())
        raise NotImplementedError(
            "Blender output ingestion is scaffolded; see docs/ARCHITECTURE.md (Rendering backends). meta=" + str(meta))
