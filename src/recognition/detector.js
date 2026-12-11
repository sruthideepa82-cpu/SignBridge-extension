import { FilesetResolver, HandLandmarker } from '@mediapipe/tasks-vision';

export async function createDetector() {
  // HandLandmarker Tasks sees the original video, not its CSS selfie reflection.
  // Keep normalized image landmarks (not worldLandmarks); the alphabet model
  // was trained on the same xyz convention. No X/Z or handedness flip here.
  const files = await FilesetResolver.forVisionTasks(chrome.runtime.getURL('vision/wasm'));
  return HandLandmarker.createFromOptions(files, {
    baseOptions: { modelAssetPath: chrome.runtime.getURL('vision/hand_landmarker.task'), delegate: 'CPU' },
    runningMode: 'VIDEO',
    numHands: 2,
    minHandDetectionConfidence: 0.5,
    minHandPresenceConfidence: 0.5,
    minTrackingConfidence: 0.5,
  });
}
