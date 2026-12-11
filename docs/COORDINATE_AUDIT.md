# Camera coordinate audit and no-hand clearing

## Findings (inspected before edits)

This checkout uses Vite + JavaScript/JSX, not TypeScript. No framework conversion was made.
The user confirmed the reported view is the **extension Live popup** (backend camera/MJPEG), not the
separate browser-camera window. The distinction below is important: only the latter has a CSS selfie mirror.

### Exact browser-to-model path

1. `src/recognition/session.js`: `getUserMedia` requests video only; no canvas capture, image reflection,
   frame rotation, or video upload is performed. The video element receives the camera stream directly.
2. `src/recognition/styles.css`: `scaleX(-1)` creates the existing selfie preview **only at display time**.
3. `src/recognition/detector.js`: MediaPipe **Tasks HandLandmarker**, VIDEO mode, reads the original video
   element with `detectForVideo`. CSS transforms do not alter its input pixels.
4. `session.js`: normalized `result.landmarks` are converted in original hand/point order to `[x, y, z]`.
   No `1 - x`, `-z`, sorting by X, left/right canonicalization, or double normalization occurs.
   `worldLandmarks` and handedness categories are not included in the static alphabet API.
5. `src/lib/apiClient.js`: JSON posts `{hands, frame_sequence}` to `/api/recognition/landmarks`.
6. `SignBridge/backend/app/schemas/recognition.py`: validates up to 2 hands, exactly 21 xyz triples each.
7. `SignBridge/backend/app/api/recognition.py`: calls `StaticRecognizer.predict` independently for each hand;
   accepted hands must agree. No camera, hand slot remapping, or axis conversion is used.
8. `SignBridge/backend/app/services/recognition_service.py`: calls `normalize_hand`.
9. `SignBridge/backend/app/services/landmark_features.py`: subtracts wrist (#0), divides **all xyz**
   by the positive 2D wrist-to-middle-MCP (#9) distance, then flattens in point/xyz order to **63 values**.
10. The existing trained classifier produces the prediction; response schema and thresholds are unchanged.

### Training and the other preview path

- `ai-engine/training/prepare_dataset.py` imports the same backend `normalize_hand`; the training script
  consumes these features. No preprocessing or dataset files were modified.
- Public static extraction in `ai-engine/public_datasets/isl_static/inspect_isl_static.py` reads source
  images as RGB, without an explicit flip, and calls the same `normalize_hand`. We cannot establish the
  original photographic mirroring convention of every public source image from this code alone.
- Backend camera frames go from OpenCV to RGB/HandLandmarker without an application flip.
- `backend/app/services/hand_detection_service.py` draws green landmarks directly into a copy of the same
  input image, using raw XY; the MJPEG stream contains the already composed image.
- The extension popup's `src/popup/CameraPreview.jsx` displays this MJPEG image; it is not the browser-camera
  window. **The browser-camera window in this checkout has no landmark overlay renderer.** No new overlay
  or axis projection has been added to invent a fix for a renderer that is not present.

## Horizontal interpretation

Across the two modes there is a **mirrored display vs unmirrored image/model space** distinction, not a
reversed model axis in the inspected code. Raw X increases towards the input image's right; on the browser selfie preview the
same point moves towards screen-left. An already aligned overlay does not prove that raw X should follow
screen-right. Applying `1 - x` to the model payload would change training features and break compatibility.

The affected **Live popup** instead shows the unreflected backend-composed image, with green dots and
video using the same image-space XY. It displays letters/confidence, not a position/depth readout. No double
flip, API reflection, or left/right-driven feature reorder was found there either. The precise origin of the
reported physical reversal remains unconfirmed without a reproducible recording or an identified movement
readout. Its preview and overlay were intentionally left unchanged.

## Handedness

The installed `@mediapipe/tasks-vision` 1.3.0 typings state that Tasks labels refer to the subject's hands,
not the viewer, and mirrored input inverts them. The browser does not mirror detector input; a CSS preview
reflection is not grounds for swapping labels. This is not a migration to the older `mp.solutions.hands` API.

The backend preserves MediaPipe `category_name` and point correspondence. The browser static-letter path
does not use the categories at all; neither screen X nor hand-array index is an anatomical identity.
Tests check label plumbing independently of image position; they do not verify a real person's handedness.
A read-only real-model check returned `Left` for `hand_thumb_up.jpg` and `Right` for its reflected image.
This demonstrates sensitivity to input reflection, not anatomical ground truth for that photo.

Reference: https://ai.google.dev/edge/mediapipe/solutions/vision/hand_landmarker

## Depth interpretation

No global depth estimator, 3D movement renderer, or reversed Z transform was found in either recognition
path. Normalized landmark Z describes depth relative to the wrist; smaller values are closer relative to
that reference. It is **not** wrist-to-camera distance. World landmarks (not used here) are in meters
relative to the hand's geometric centre, also not absolute camera position.

The classifier deliberately removes translation and apparent hand scale. Thus physical approach/recede
cannot be inferred from these normalized 63 handshape features. There is no evidence to justify negating Z.
The reported backward movement cannot be conclusively attributed to a code defect in this checkout.

For a future, separately specified motion indicator, compare temporal palm scale or hand bounding-box area
in input-image space, preferably in pixels with consistent aspect ratio and camera settings. These are
only proxies: rotation, finger spread, tracking jitter, occlusion, hand identity switches, and camera zoom
can change them without a change in camera distance. No such indicator or extra classifier feature was added.

## Confirmed no-hand bug and minimal fix

The old loop awaited the network before detecting the next frame and posted empty arrays to get a
`no_hand` result. Clearing therefore depended on network latency/availability. The fix keeps 200 ms local
detection running with at most one prediction request in flight. No-hand detections synchronously emit a
local `no_hand` state with null label/confidence, send no request, and invalidate earlier responses/errors
using a hand-presence epoch. Returning hands resume requests after any outstanding request settles.
This confirmed latency fix applies to the browser-camera window, not the backend-owned Live popup.

In the legacy Live path, code already returns `no_hand` before calling the classifier, and the popup maps
that status to null letter/confidence. Added endpoint/UI regressions verify recognition -> no hand -> recognition.
We have not reproduced the reported physical clearing failure in this mode; an installed-version mismatch,
continued MediaPipe detections, or delayed/stalled polling requires a browser/network trace, not an axis flip.

Stop/close still aborts the session request and releases detector/camera. No camera preview geometry,
model weights, input/response schema, or model normalization logic changed. Raw video remains local.

## Regression checks and limitations

- Synthetic left/right image translation checks preserve raw payload XYZ and all 63 values.
- Synthetic Left/Right categories preserve correspondence, never deriving identity from screen position.
- Synthetic approach/recede scale checks preserve relative Z and show the existing scale invariance.
- Backend annotation tests check raw XY pixel alignment and reflecting the complete composed image.
- A real MediaPipe photo is classified through both browser and legacy API paths, compared with direct
  existing model inference using the training formula.
- No-hand tests cover empty startup, confidence clearing, continued detection during slow requests,
  stale success/failure, reappearance, and single-request backpressure, plus legacy endpoint/UI transitions.
- Synthetic tests and photo fixtures do not validate physical-camera motion or actual browser rendering.

The active alphabet bundle was read only: both bundle `feature_count` and model `n_features_in_` are **63**.
SHA-256 before edits: `60ad75cbdad2cdfd7857d92d5ad4b34c86988481dd36582587ac3a20a90bfd68`.
The hash was rechecked after edits and is unchanged. The `normalize_hand` function AST is also unchanged,
and API schema, endpoint, and recognizer source match HEAD (the normalization file changed only in its module comment).

Validation run:

| Command | Result |
| --- | --- |
| Extension `npm test` | 229 passed |
| Extension `npm run build` | Passed |
| Backend `python -m pytest -q` | 312 passed, 3 hardware tests skipped |
| Backend `python -m pytest tests/test_coordinate_contract.py -q` after adding the final legacy endpoint regression | 13 passed |

The full backend run included the first 12 coordinate tests. The targeted rerun includes those 12 plus
the subsequently added legacy endpoint regression; these counts must not be added as disjoint suites.
No physical webcam test was run, and no live-browser motion result is claimed.

## Manual browser checklist (required)

1. Rebuild and reload the extension from `dist/`. First reproduce in **Live -> Start recognition**, the reported
   affected view. Check image-right motion in the unmirrored MJPEG and dots moving with their fingers. Keep
   this distinct from the browser-camera mode; do not run both camera owners together.
2. Move a hand horizontally in both directions. The selfie preview should retain its current behaviour.
   In DevTools Network, inspect landmark JSON only if needed: raw X is input-image X, not selfie-screen X.
   Do not save or share raw landmark payloads without consent.
3. Test the person's left and right hands separately. Do not equate viewer-left with anatomical Left.
   This window does not currently display handedness labels; inspect raw detector output in a local debugger
   if validating MediaPipe's anatomical classification. Do not add labels to the API contract.
4. Keep the handshape/rotation steady while approaching/receding. Its image footprint should grow/shrink,
   but wrist-relative Z is not a distance readout. Do not expect the static letter classifier to report motion.
5. In the legacy backend preview, check green dots stay on fingers. If the browser window shows an overlay,
   record which installed extension version/page is being used; that renderer is not in this checkout.
6. In Live, recognize a letter and remove the hand. Inspect `/api/recognition/latest`: `no_hand` should
   have null label/confidence, and the displayed letter/meter should clear. If the response remains
   `recognized`, check whether dots still appear (continued detections). The legacy GET poll continues by design.
   Then stop this mode and open **Browser recognition**: no-hand must clear at the next local detection, and
   no new recognition POSTs should occur. Repeat under network throttling with a prediction still pending.
7. Return a hand: requests and predictions resume; a pre-disappearance response must not restore a letter.
8. Verify supported alphabet letters still work, then repeat Stop, close, permission denial, and restart.
