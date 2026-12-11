# Browser-owned camera: first migration slice

The extension can now capture its own camera in `recognition.html`, extract MediaPipe hand landmarks locally,
and send them to `POST /api/recognition/landmarks`. The endpoint uses the existing experimental static-letter
classifier without opening the backend camera. This is not a trained temporal ISL word model.

## Try locally

1. Restart the updated backend in `D:\Ctrl+ME\PROJECTS\SignBridge\backend`.
2. Run `npm ci` and `npm run build` in the extension project.
3. Load/reload `dist/` in Chrome or Edge 116+.
4. Stop any existing backend recognition session. In the popup's Live tab, choose **Open browser recognition**.
5. Read the disclosure, tick consent, and choose **Start browser camera**. Allow camera permission when prompted.
6. Use **Stop camera**, or close the camera window, to release capture.

The first build downloads the versioned MediaPipe hand-landmarker model and verifies its SHA-256. Subsequent
builds reuse the verified cache. WASM and the model are bundled in `dist/vision/`; no CDN scripts are executed
at runtime. The model is for landmark detection, not ISL classification. No microphone access is requested.

The preview is mirrored using CSS; the detector receives unmirrored video, matching the backend's OpenCV
capture convention. Only up to two hands, each with 21 xyz points, and a frame sequence are sent. There is
one request in flight at a time and no stale-frame queue. Detection runs independently of network completion
at a 200 ms cadence (up to five requests/second when hands are present). Empty detections clear the displayed
letter/confidence locally, skip recognition requests, and invalidate old responses. Recognition resumes on a
new hand frame after any outstanding request settles.
Results stay in this window; this initial slice does not feed the popup composer or persist captions.

Coordinate audit, compatibility details, and the physical movement checklist: `docs/COORDINATE_AUDIT.md`.

## Hosted configuration

Set `VITE_BACKEND_ORIGIN=https://your-actual-api-host` in a local `.env` and rebuild. Do not use the example
hostname literally. The build updates the generated manifest to request only that origin, and the transcription
URL automatically uses `wss://`. Plain HTTP is rejected except for loopback development. No API keys or other
secrets belong in `VITE_*` values: they are embedded in the extension.

Hosted builds disable the old backend-camera controls and do not poll shared server-camera recognition.
The deployed backend must contain the new landmarks endpoint. Keep the pinned extension origin in the backend's
allow-list for transcription. Hosting alone does not add authentication or fix camera coexistence with Meet.

**This is not a production hosted deployment.** Before exposing the API publicly, implement real user
authentication and authorization, HTTPS/WSS, per-user quotas and rate limits, request-body limits, model
resource limits, and a reviewed consent/retention policy. Configure the gateway not to log request bodies.
An extension ID or CORS/origin check is not authentication. There is no deployed server or login flow in this change.

## API contract

```json
{
  "hands": [[[0.1, 0.2, -0.01]]],
  "frame_sequence": 1
}
```

The abbreviated example shows the nesting only: each hand must contain exactly **21** xyz triples, and there
may be 0–2 hands. Coordinates must be finite and within defensive bounds; the positive integer sequence is
echoed in the existing `RecognitionResponse`. Empty hands produce `no_hand` when a model is available. A
missing model produces `no_model`, never guessed letters. Degenerate hands are uncertain. Requests are
independent: no shared camera state or stored landmark history is used.

## Manual browser checks still required

- Camera grant, denial, revoked permission, and missing/disconnected webcam.
- Start/stop/restart and closing the window during model loading or a permission prompt.
- Local WASM/model loading under the extension CSP, including an offline runtime check.
- Verify network requests contain only landmark JSON, never image/audio data.
- Backend unavailable, old backend returning 404, request timeout, and missing recognition model.
- Confirm Stop/close releases the camera indicator and no further requests are sent.
- Held letter, no hand, and disagreeing hands; results do not establish real-world accuracy.
- Meet camera coexistence on the target machine; use one camera owner if simultaneous access fails.
- Actual HTTPS deployment after authentication/limits are implemented.

Automated tests use fake media/detector objects. They do not establish camera compatibility, browser WASM
execution, or recognition accuracy. The previous local camera mode remains available for comparison.
