"""pytest: loyiha ildizini sys.path ga qo'shadi (tests paketi import qilinishi uchun). Tarmoq/kalit kerak emas."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("BOT_TOKEN", "1:x")


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_gemini_state():
    """v6.19: geminitr model xotirasi (oxirgi ishlagan/yaroqsiz modellar) testlar orasida oqib o'tmasin."""
    gt = sys.modules.get("geminitr")
    if gt is not None and hasattr(gt, "reset_state"):
        gt.reset_state()
    yield
