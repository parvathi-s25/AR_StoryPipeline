# AR Storytelling — WebXR Frontend

A WebXR AR client that captures a photo of a physical page, sends it to a Python backend pipeline, receives animated GLB characters, and places them on the detected page surface in AR.

---

## Architecture

```
Browser (this project)
  │
  │  1. User captures a photo of a physical page
  │  2. Photo is POST-ed to the Python pipeline backend
  │  3. Backend returns [{ id, glbUrl }] — one entry per animated character
  │  4. GLBs are loaded into Three.js and placed on the AR page anchor
  │
  └──► Python Pipeline Backend (separate project)
           POST /animate  ← receives image
           returns JSON   → [{ "id": "...", "glbUrl": "..." }]
```

The frontend has no image storage of its own. It sends the captured image directly to the `/animate` endpoint and expects animated GLBs in return.

---

## Project structure

```
ar-storytelling/
├── public/
│   ├── assets/
│   │   └── characters/       put static GLB files here for offline testing
│   └── story/
│       └── demo-scene.json   fallback story used when no backend GLBs arrive
├── src/
│   ├── capture/
│   │   ├── AnimationAPIClient.js   POST image → backend, receive GLB URLs
│   │   ├── CameraCaptureFlow.js    camera UI, quality check, trigger upload
│   │   └── ImageQuality.js        blur / exposure / resolution scoring
│   ├── core/
│   │   ├── AppState.js             central state, EventTarget-based
│   │   ├── BoundaryClamp.js        keeps characters inside the page rect
│   │   ├── PageAnchor.js           locked page plane in world space
│   │   └── TrackingConfidence.js   hit-test quality tracking
│   ├── render/
│   │   ├── DebugPageRenderer.js    dev overlay: page rect + actor dot
│   │   ├── SceneFactory.js         Three.js renderer, scene, camera, reticle
│   │   └── StoryCharacterRenderer.js  loads GLBs, runs timeline, animates
│   ├── ui/
│   │   ├── ARBootOverlay.js        instruction / loading overlay
│   │   └── DebugPanel.js           dev panel with live state JSON
│   ├── utils/
│   │   └── math.js
│   ├── vision/
│   │   ├── BoundaryPreview.js      canvas overlay for detected page corners
│   │   ├── OpenCVLoader.js         lazy OpenCV.js loader
│   │   └── PageBoundaryDetector.js OpenCV contour → page quad
│   ├── webxr/
│   │   └── WebXRHitTestManager.js  WebXR hit-test lifecycle
│   ├── main.js                     app entry point
│   └── styles.css
├── .env.example
├── index.html
├── package.json
└── vite.config.js
```

---

## Environment variables

Create a `.env` file in the project root:

```text
VITE_ANIMATION_API_URL=https://your-pipeline-backend-url
```

In development the Vite proxy rewrites `/animation-proxy/*` requests to your backend, bypassing CORS and the ngrok browser interstitial. In production your Python backend must have CORS configured to accept requests from your deployed frontend origin.

Restart Vite after changing `.env`.

---

## Run locally

```bash
npm install
npm run dev
```

For phone testing on the same Wi-Fi:

```bash
npm run dev -- --host 0.0.0.0
```

Open the network URL shown by Vite on your phone (requires HTTPS for WebXR — see note below).

---

## Backend API contract

The frontend POSTs to `POST /animate` with a `multipart/form-data` body:

| Field | Type | Description |
|---|---|---|
| `image` | file | JPEG image of the captured page |

The backend must respond with one of:

**JSON array (recommended):**
```json
[
  { "id": "hero",  "glbUrl": "https://your-backend/cache/hero.glb" },
  { "id": "guide", "glbUrl": "https://your-backend/cache/guide.glb" }
]
```

**Single GLB binary** (`Content-Type: model/gltf-binary` or `application/octet-stream`):
The frontend wraps it in a `blob:` URL automatically.

The `id` field is optional but recommended — it is used as the character label in the debug panel. The `glbUrl` must be fetchable by the browser (CORS-enabled or same-origin).

---

## Offline / fallback mode

If the backend is unreachable or returns no GLBs, `StoryCharacterRenderer` falls back to `public/story/demo-scene.json`. Characters with `assetUrl: null` render as coloured capsule placeholders so the AR placement, boundary clamp, and timeline logic can be verified without a live backend.

To test with a static GLB:

1. Put your `.glb` file in `public/assets/characters/`
2. Edit `public/story/demo-scene.json` and set `"assetUrl": "/assets/characters/your-file.glb"`

---

## WebXR requirements

The AR hit-test session requires:

- Android Chrome on an ARCore-supported device
- Google Play Services for AR installed and enabled
- HTTPS — WebXR is blocked on plain HTTP

For local HTTPS development, `@vitejs/plugin-basic-ssl` is already configured. Accept the self-signed certificate warning in the browser.

---

## Phase 4 character animation

`StoryCharacterRenderer.reloadFromGLBs()` accepts the array returned by the backend and loads each GLB via `GLTFLoader`. Animation clip name `Idle` is played by default; if no clip named `Idle` exists the first clip in the file is used. Static GLBs (no animation clips) render as unanimated meshes.

Characters are positioned in page-local XZ coordinates, clamped inside the locked page boundary, and scaled by the detected hand size when hand-tracking is available.
