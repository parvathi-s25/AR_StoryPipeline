"""
Project folder paths.
"""

from pathlib import Path

# Root directory of the project
ROOT_DIR = Path(__file__).resolve().parent.parent

# Assets
ASSETS_DIR = ROOT_DIR / "assets"
CHARACTERS_DIR = ASSETS_DIR / "characters"
ENVIRONMENTS_DIR = ASSETS_DIR / "environments"
PROPS_DIR = ASSETS_DIR / "props"

# Stories
STORIES_DIR = ROOT_DIR / "stories"

# Cache
CACHE_DIR = ROOT_DIR / "cache"
GENERATED_DIR = CACHE_DIR / "models"
RIGGED_DIR = CACHE_DIR / "rigged"
ANIMATED_DIR = CACHE_DIR / "animated"

# Output
OUTPUT_DIR = ROOT_DIR / "output"

# Config
CONFIG_DIR = ROOT_DIR / "config"