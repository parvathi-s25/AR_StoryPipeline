"""
Global project settings.
"""

# Project Name
PROJECT_NAME = "AR StoryTelling Pipeline"

# Supported file extensions
MODEL_EXTENSION = ".glb"
JSON_EXTENSION = ".json"

# Default animation if none is specified
DEFAULT_ANIMATION = "idle"

# Cache settings
USE_CACHE = True

# Logging
LOG_LEVEL = "INFO"

# Meshy API Configuration
MESHY_API_URL = "https://api.meshy.ai"
MESHY_POLL_INTERVAL_SECONDS = 10
MESHY_TIMEOUT_SECONDS = 600

# Mapping of standard animation strings to Meshy Action IDs (range [0, 696])
MESHY_ANIMATION_MAPPING = {
    "idle": 0,
    "walk": 11,      # Default Walk (locomotion)
    "namaste": 0,    # Fallback to Idle or custom greeting if supported
}