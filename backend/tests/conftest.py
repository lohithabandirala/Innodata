import os
import sys
import tempfile
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="boardsight_test_")
os.environ["BOARDSIGHT_DATA_DIR"] = _TMP
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP}/test.db"
os.environ.pop("INSPECTOR_TOKEN", None)
for k in ("OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
    os.environ.pop(k, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import random  # noqa: E402

import pytest  # noqa: E402

from app.schemas.dataset import GenerationConfig  # noqa: E402


@pytest.fixture(scope="session")
def cfg():
    return GenerationConfig(name="test", image_count=12, questions_per_image=4, counterfactual_pairs=1, robustness_boards=0, seed=99)


@pytest.fixture(scope="session")
def renderer():
    from app.synthetic_generator.renderers import get_renderer
    return get_renderer("pillow")


@pytest.fixture(scope="session")
def samples(cfg, renderer):
    from app.dataset_management.pipeline import make_standard_sample
    return [make_standard_sample(cfg, i, renderer) for i in range(6)]
