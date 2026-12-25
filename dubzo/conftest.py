"""pytest: loyiha ildizini sys.path ga qo'shadi (tests paketi import qilinishi uchun). Tarmoq/kalit kerak emas."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("BOT_TOKEN", "1:x")
