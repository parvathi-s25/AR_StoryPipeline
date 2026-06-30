"""
server.py

Flask HTTP server — the integration point between the WebAR frontend and the
Python pipeline.

Endpoints
---------
POST /animate
    Accepts a captured JPEG image, runs the pipeline against the configured
    story file, and returns a JSON array of { id, glbUrl } for every
    character the pipeline produced with status="ready".

GET /files/<path>
    Serves generated model files (GLBs) from the project's output and cache
    directories.  Requests for paths outside those directories are rejected
    with 403.

GET /health
    Liveness probe — returns { "status": "ok" }.

Environment variables
---------------------
PORT                 TCP port to listen on.              Default: 5000
FLASK_DEBUG          Enable Werkzeug reloader/debugger.  Default: false
DEFAULT_STORY_FILE   Absolute or ROOT_DIR-relative path to the scene JSON
                     that the pipeline runs.             Default: stories/vamana/scene1.json
CORS_ORIGINS         Comma-separated allowed origins.    Default: * (all)
                     In production set this to your deployed frontend URL.

Provider wiring
---------------
This file is the only place that imports and instantiates concrete providers,
following the same rule as run_pipeline.py.  To switch to MeshyProvider:
  1. Implement services/providers/meshy_provider.py.
  2. Uncomment the two TODO lines below.
  3. Set MESHY_API_KEY in the environment.
  No other file needs to change.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory
from flask_cors import CORS

from config.paths import CACHE_DIR, OUTPUT_DIR, ROOT_DIR, STORIES_DIR
from pipeline.orchestrator import PipelineOrchestrator
from services.providers import ProviderRegistry, StubProvider
from services.providers.provider import CharacterProvider
from services.providers.meshy_provider import MeshyProvider

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Flask app
# ---------------------------------------------------------------------------

app = Flask(__name__)

_cors_origins = [
    o.strip()
    for o in os.environ.get("CORS_ORIGINS", "*").split(",")
    if o.strip()
]
CORS(app, origins=_cors_origins)

# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _resolve_story(raw: str) -> Path:
    """Return an absolute Path for *raw*, resolving relative paths from ROOT_DIR."""
    p = Path(raw)
    return p if p.is_absolute() else ROOT_DIR / p


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Where uploaded images are persisted for later MeshyProvider consumption.
_UPLOAD_DIR: Path = CACHE_DIR / "input"
_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# Default scene JSON if the caller does not specify one via the `story` form field.
_DEFAULT_STORY_FILE: Path = _resolve_story(
    os.environ.get("DEFAULT_STORY_FILE", "")
    or str(STORIES_DIR / "vamana" / "scene1.json")
)

# Only files under these directories may be served via GET /files/<path>.
_ALLOWED_SERVE_DIRS: tuple[Path, ...] = (
    OUTPUT_DIR.resolve(),
    CACHE_DIR.resolve(),
)


def _build_provider() -> CharacterProvider:
    """
    Instantiate and return the active provider.

    This is the single place in the server that knows about concrete
    providers.  Swap set_active("stub") → set_active("meshy") here once
    MeshyProvider is ready.
    """
    registry = ProviderRegistry().register(StubProvider())
    
    api_key = os.environ.get("MESHY_API_KEY")
    if api_key:
        registry.register(MeshyProvider(api_key=api_key))
        registry.set_active("meshy")
    else:
        logger.warning("MESHY_API_KEY environment variable not found. Falling back to 'stub' provider.")
        registry.set_active("stub")
        
    return registry.get_active()



def _save_upload(image_file, job_id: str) -> Path:
    """Save the uploaded file to the input cache and return the saved path."""
    suffix = Path(image_file.filename).suffix if image_file.filename else ".jpg"
    dest = _UPLOAD_DIR / f"{job_id}{suffix}"
    image_file.save(str(dest))
    logger.info("Uploaded image saved: %s", dest)
    return dest


def _model_path_to_url(model_path: str | None, base_url: str) -> str | None:
    """
    Convert a manifest ``model_path`` string to a public ``/files/`` URL.

    Handles both absolute paths and ROOT_DIR-relative paths.  Returns None
    if the path is missing or resolves outside the allowed directories.
    """
    if not model_path:
        return None

    path = Path(model_path)
    if not path.is_absolute():
        path = ROOT_DIR / path
    path = path.resolve()

    # Security: only serve files inside the declared allowed directories.
    path_str = str(path)
    if not any(path_str.startswith(str(d)) for d in _ALLOWED_SERVE_DIRS):
        logger.warning("Refused to expose path outside allowed dirs: %s", path)
        return None

    try:
        rel = path.relative_to(ROOT_DIR.resolve())
    except ValueError:
        logger.warning("Could not make path relative to ROOT_DIR: %s", path)
        return None

    # as_posix() gives forward slashes on all platforms (important on Windows).
    return f"{base_url.rstrip('/')}/files/{rel.as_posix()}"


def _characters_from_manifest(manifest_path: Path) -> list[dict]:
    """Read and return the characters list from a manifest.json file."""
    with manifest_path.open("r", encoding="utf-8") as fh:
        return json.load(fh).get("characters", [])


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.route("/animate", methods=["POST"])
def animate():
    """
    POST /animate
    -------------
    Accepts a multipart/form-data request with:
      image  (required)  JPEG file captured by the WebAR frontend.
      story  (optional)  ROOT_DIR-relative or absolute path to a scene JSON.
                         Defaults to DEFAULT_STORY_FILE.

    Returns 200 with a JSON array on success:
      [{ "id": "vamana", "glbUrl": "http://host/files/cache/animated/..." }, ...]

    Returns 400 when the image field is missing.
    Returns 500 when the pipeline raises an exception.
    Characters with status != "ready" or unresolvable paths are silently
    excluded — the array may be empty if all characters failed.
    """
    if "image" not in request.files:
        return jsonify({"error": "Missing required field: image"}), 400

    image_file = request.files["image"]
    if not image_file.filename:
        return jsonify({"error": "Uploaded file has no filename"}), 400

    job_id = str(uuid.uuid4())
    logger.info("Job %s — image: %s", job_id, image_file.filename)

    # Persist the image so MeshyProvider can find it by job_id when implemented.
    _save_upload(image_file, job_id)

    # Resolve which scene file to run.
    story_raw = request.form.get("story", "")
    story_file = _resolve_story(story_raw) if story_raw else _DEFAULT_STORY_FILE

    if not story_file.exists():
        logger.error("Story file not found: %s", story_file)
        return jsonify({"error": f"Story file not found: {story_file}"}), 500

    logger.info("Job %s — story: %s", job_id, story_file)

    # Run the pipeline.
    try:
        provider = _build_provider()
        pipeline = PipelineOrchestrator(
            scene_file=story_file,
            generator=provider,
            rigger=provider,
            animator=provider,
        )
        package = pipeline.run()
    except Exception as exc:
        logger.exception("Pipeline failed for job %s", job_id)
        return jsonify({"error": str(exc)}), 500

    # Build the JSON response from the exported manifest.
    base_url = request.host_url
    characters = _characters_from_manifest(package.manifest_path)

    result: list[dict] = []
    for ch in characters:
        if ch.get("status") != "ready":
            logger.warning(
                "Job %s — character '%s' excluded (status=%r)",
                job_id,
                ch.get("id"),
                ch.get("status"),
            )
            continue

        glb_url = _model_path_to_url(ch.get("model_path"), base_url)
        if not glb_url:
            logger.warning(
                "Job %s — character '%s' excluded (model_path unresolvable: %r)",
                job_id,
                ch.get("id"),
                ch.get("model_path"),
            )
            continue

        result.append({"id": ch["id"], "glbUrl": glb_url})

    logger.info("Job %s — returning %d character(s)", job_id, len(result))
    return jsonify(result)


@app.route("/files/<path:filepath>", methods=["GET"])
def serve_file(filepath: str):
    """
    GET /files/<path>

    Serves model files (GLBs, JSONs, etc.) generated by the pipeline.
    Only files within OUTPUT_DIR and CACHE_DIR are accessible.
    Requests for paths outside those directories return 403.
    """
    full_path = (ROOT_DIR / filepath).resolve()
    full_path_str = str(full_path)

    if not any(full_path_str.startswith(str(d)) for d in _ALLOWED_SERVE_DIRS):
        abort(403)

    if not full_path.exists():
        abort(404)

    mimetype = "model/gltf-binary" if full_path.suffix.lower() == ".glb" else None

    return send_from_directory(
        str(full_path.parent),
        full_path.name,
        mimetype=mimetype,
    )


@app.route("/health", methods=["GET"])
def health():
    """Liveness probe — confirms the server is running."""
    return jsonify({
        "status": "ok",
        "defaultStory": str(_DEFAULT_STORY_FILE),
    })


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    logger.info("Server starting on port %d (debug=%s)", port, debug)
    app.run(host="0.0.0.0", port=port, debug=debug)
