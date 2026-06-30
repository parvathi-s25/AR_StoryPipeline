"""
meshy_provider.py

MeshyProvider — concrete implementation of CharacterProvider.
Communicates with Meshy API to perform text-to-3D generation, auto-rigging,
and animation, downloading the resulting assets to the project cache folders.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any
import requests

from config.paths import ANIMATED_DIR, GENERATED_DIR, RIGGED_DIR
from config.settings import (
    MESHY_API_URL,
    MESHY_POLL_INTERVAL_SECONDS,
    MESHY_TIMEOUT_SECONDS,
    MESHY_ANIMATION_MAPPING,
)
from services.providers.provider import CharacterProvider

logger = logging.getLogger(__name__)


class MeshyProvider(CharacterProvider):
    """
    Concrete CharacterProvider that uses the Meshy API to sequence:
      1. Text-to-3D (generate) -> 3D model geometry & textures
      2. Rigging (rig)         -> skeletal armature binding
      3. Animation (animate)   -> motion clip baking
    """

    def __init__(self, api_key: str) -> None:
        if not api_key:
            raise ValueError("Meshy API key is required but was empty.")
        self._api_key = api_key

        # In-memory lookup tables to map local file paths back to Meshy task IDs
        # across sequential pipeline stages.
        self._task_ids: dict[Path, str] = {}
        self._rig_task_ids: dict[Path, str] = {}

    @property
    def name(self) -> str:
        return "meshy"

    # ------------------------------------------------------------------
    # CharacterGenerator
    # ------------------------------------------------------------------

    def generate(self, character_definition: dict[str, Any]) -> Path:
        """
        Create a 3D model via Meshy Text-to-3D (Preview followed by Refine).
        """
        prompt: str = character_definition.get("prompt", "")
        if not prompt:
            raise ValueError(
                f"Prompt is missing in character definition: {character_definition}"
            )
        art_style: str = character_definition.get("art_style", "cartoon")

        logger.info(
            "[MeshyProvider] Starting Text-to-3D Generation for prompt: %r",
            prompt,
        )

        headers = self._headers()

        # Step A: Create Preview Task (Geometry generation)
        preview_payload = {
            "mode": "preview",
            "prompt": prompt,
            "art_style": art_style,
        }
        preview_url = f"{MESHY_API_URL}/openapi/v2/text-to-3d"
        logger.debug("POST %s: %s", preview_url, preview_payload)
        
        response = requests.post(preview_url, json=preview_payload, headers=headers)
        response.raise_for_status()
        resp_json = response.json()
        
        preview_task_id = resp_json.get("result") or resp_json.get("id")
        if not preview_task_id:
            raise RuntimeError(
                f"Failed to retrieve preview task ID from response: {resp_json}"
            )

        logger.info("[MeshyProvider] Preview task created. ID: %s", preview_task_id)

        # Poll Preview Task
        status_url = f"{MESHY_API_URL}/openapi/v2/text-to-3d/{preview_task_id}"
        self._poll_task(status_url, "Text-to-3D Preview")

        # Step B: Create Refine Task (Texturing)
        refine_payload = {
            "mode": "refine",
            "input_task_id": preview_task_id,
        }
        logger.info("[MeshyProvider] Starting refinement for task: %s", preview_task_id)
        
        response = requests.post(preview_url, json=refine_payload, headers=headers)
        response.raise_for_status()
        resp_json = response.json()
        
        refine_task_id = resp_json.get("result") or resp_json.get("id")
        if not refine_task_id:
            raise RuntimeError(
                f"Failed to retrieve refine task ID from response: {resp_json}"
            )

        logger.info("[MeshyProvider] Refine task created. ID: %s", refine_task_id)

        # Poll Refine Task
        refine_status_url = f"{MESHY_API_URL}/openapi/v2/text-to-3d/{refine_task_id}"
        refine_data = self._poll_task(refine_status_url, "Text-to-3D Refine")

        # Extract GLB URL and download
        model_urls = refine_data.get("model_urls", {})
        glb_url = model_urls.get("glb") or refine_data.get("model_url")
        if not glb_url:
            raise RuntimeError(
                f"No GLB URL found in successful refine task response: {refine_data}"
            )

        GENERATED_DIR.mkdir(parents=True, exist_ok=True)
        local_path = GENERATED_DIR / f"{refine_task_id}.glb"
        logger.info("[MeshyProvider] Downloading generated GLB from %s to %s", glb_url, local_path)
        self._download_file(glb_url, local_path)
        self._validate_glb(local_path)

        # Keep track of task ID mapping
        self._task_ids[local_path] = refine_task_id
        return local_path.resolve()

    # ------------------------------------------------------------------
    # CharacterRigger
    # ------------------------------------------------------------------

    def rig(self, model_path: Path) -> Path:
        """
        Rig the model generated in the previous step using Meshy Rigging.
        """
        logger.info("[MeshyProvider] Starting auto-rigging for: %s", model_path)

        # Attempt to retrieve Text-to-3D task ID for the local model path
        input_task_id = self._task_ids.get(model_path.resolve()) or self._task_ids.get(model_path)
        if not input_task_id:
            raise ValueError(
                f"No Meshy Text-to-3D task ID mapped for model path: {model_path}. "
                "Rigging requires a model generated by Meshy in the same session."
            )

        headers = self._headers()
        rigging_payload = {
            "input_task_id": input_task_id,
        }
        rigging_url = f"{MESHY_API_URL}/openapi/v1/rigging"
        logger.debug("POST %s: %s", rigging_url, rigging_payload)

        # Handle potential rate-limits or temporary endpoint disconnects
        response = requests.post(rigging_url, json=rigging_payload, headers=headers)
        response.raise_for_status()
        resp_json = response.json()

        rigging_task_id = resp_json.get("result") or resp_json.get("id")
        if not rigging_task_id:
            raise RuntimeError(
                f"Failed to retrieve rigging task ID from response: {resp_json}"
            )

        logger.info("[MeshyProvider] Rigging task created. ID: %s", rigging_task_id)

        # Poll Rigging Task
        status_url = f"{MESHY_API_URL}/openapi/v1/rigging/{rigging_task_id}"
        rig_data = self._poll_task(status_url, "Auto-Rigging")

        glb_url = rig_data.get("model_url") or rig_data.get("model_urls", {}).get("glb")
        if not glb_url:
            raise RuntimeError(
                f"No model URL found in successful rigging task response: {rig_data}"
            )

        RIGGED_DIR.mkdir(parents=True, exist_ok=True)
        local_path = RIGGED_DIR / f"{rigging_task_id}.glb"
        logger.info("[MeshyProvider] Downloading rigged GLB to: %s", local_path)
        self._download_file(glb_url, local_path)
        self._validate_glb(local_path)

        # Map local rigged path to rigging task ID
        self._rig_task_ids[local_path.resolve()] = rigging_task_id
        self._rig_task_ids[local_path] = rigging_task_id

        return local_path.resolve()

    # ------------------------------------------------------------------
    # CharacterAnimator
    # ------------------------------------------------------------------

    def animate(self, model_path: Path, animation: str) -> Path:
        """
        Animate the rigged model using Meshy Animation presets.
        """
        logger.info(
            "[MeshyProvider] Starting animation %r for model: %s",
            animation,
            model_path,
        )

        rig_task_id = self._rig_task_ids.get(model_path.resolve()) or self._rig_task_ids.get(model_path)
        if not rig_task_id:
            raise ValueError(
                f"No rigging task ID mapped for model path: {model_path}. "
                "Animation requires a model rigged by Meshy in the same session."
            )

        # Map animation name to action ID
        action_id = self._map_animation_to_action_id(animation)
        logger.info(
            "[MeshyProvider] Mapping animation %r to action_id: %d",
            animation,
            action_id,
        )

        headers = self._headers()
        animation_payload = {
            "rig_task_id": rig_task_id,
            "action_id": action_id,
        }
        animation_url = f"{MESHY_API_URL}/openapi/v1/animations"
        logger.debug("POST %s: %s", animation_url, animation_payload)

        response = requests.post(animation_url, json=animation_payload, headers=headers)
        response.raise_for_status()
        resp_json = response.json()

        animation_task_id = resp_json.get("result") or resp_json.get("id")
        if not animation_task_id:
            raise RuntimeError(
                f"Failed to retrieve animation task ID from response: {resp_json}"
            )

        logger.info("[MeshyProvider] Animation task created. ID: %s", animation_task_id)

        # Poll Animation Task
        status_url = f"{MESHY_API_URL}/openapi/v1/animations/{animation_task_id}"
        anim_data = self._poll_task(status_url, "Animation")

        glb_url = anim_data.get("model_url") or anim_data.get("model_urls", {}).get("glb")
        if not glb_url:
            raise RuntimeError(
                f"No model URL found in successful animation task response: {anim_data}"
            )

        ANIMATED_DIR.mkdir(parents=True, exist_ok=True)
        local_path = ANIMATED_DIR / f"{animation_task_id}.glb"
        logger.info("[MeshyProvider] Downloading animated GLB to: %s", local_path)
        self._download_file(glb_url, local_path)
        self._validate_glb(local_path)

        return local_path.resolve()

    # ------------------------------------------------------------------
    # Private Helpers
    # ------------------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

    def _poll_task(self, url: str, stage_name: str) -> dict[str, Any]:
        """
        Poll the task URL until the task finishes.
        Returns the completed task response dict.
        """
        headers = self._headers()
        start_time = time.time()

        while True:
            elapsed = time.time() - start_time
            if elapsed > MESHY_TIMEOUT_SECONDS:
                raise TimeoutError(
                    f"Task polling for {stage_name} exceeded maximum timeout of "
                    f"{MESHY_TIMEOUT_SECONDS}s."
                )

            logger.debug("GET %s (elapsed: %.1fs)", url, elapsed)
            response = requests.get(url, headers=headers)
            response.raise_for_status()
            data = response.json()

            status = data.get("status")
            logger.info(
                "[MeshyProvider] Polling %s status: %s (%.1fs)",
                stage_name,
                status,
                elapsed,
            )

            if status == "SUCCEEDED":
                return data
            elif status in ("FAILED", "EXPIRED", "CANCELLED"):
                task_id = data.get("id") or data.get("result")
                error_msg = data.get("task_error", {}).get("message") or "Unknown API error"
                raise RuntimeError(
                    f"Meshy {stage_name} task {task_id} stopped with status {status!r}. "
                    f"Error: {error_msg}"
                )

            time.sleep(MESHY_POLL_INTERVAL_SECONDS)

    def _download_file(self, url: str, dest_path: Path) -> None:
        """
        Stream download files from the remote URL to a local destination.
        """
        response = requests.get(url, stream=True)
        response.raise_for_status()
        with dest_path.open("wb") as fh:
            for chunk in response.iter_content(chunk_size=16384):
                fh.write(chunk)

    def _validate_glb(self, path: Path) -> None:
        """
        Validate that the file at path is a valid binary glTF (GLB) file.
        Checks existence, minimum size, and standard magic headers.
        """
        if not path.exists():
            raise FileNotFoundError(f"Downloaded GLB file not found: {path}")

        size = path.stat().st_size
        if size < 12:
            raise ValueError(f"Downloaded GLB file {path} is too small ({size} bytes).")

        with path.open("rb") as fh:
            magic = fh.read(4)
            version = int.from_bytes(fh.read(4), byteorder="little")
            length = int.from_bytes(fh.read(4), byteorder="little")

        if magic != b"glTF":
            raise ValueError(
                f"Invalid GLB header magic bytes. Expected b'glTF', got {magic!r}. "
                "The downloaded file might be corrupted or an HTML error page."
            )

        if length <= 0:
            raise ValueError(f"Invalid GLB length field in header: {length}")

    def _map_animation_to_action_id(self, animation: str) -> int:
        """
        Translate user-defined animation label to Meshy integer Action ID.
        """
        clean_name = str(animation).strip().lower()

        # If already an integer ID, parse and return
        if clean_name.isdigit():
            return int(clean_name)

        # Look up preset mapping
        if clean_name in MESHY_ANIMATION_MAPPING:
            return MESHY_ANIMATION_MAPPING[clean_name]

        # Log warning and return default (0 = Idle)
        logger.warning(
            "[MeshyProvider] Animation label %r not mapped to an action_id in settings. "
            "Defaulting to 0 (Idle).",
            animation,
        )
        return 0
