import { API_BASE, CAMERA_CONTROL_TIMEOUT_MS, REQUEST_TIMEOUT_MS } from './config.js';
import { messageForError } from './messages.js';

export class ApiError extends Error {
  constructor(message, { status = null, code = 'unknown_error' } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

// Calls the existing SignBridge backend. Errors keep the backend's own code (for example camera_unavailable), so the
// popup can explain them. A missing backend becomes backend_unreachable, never a silent empty result.
export async function apiRequest(path, { method = 'GET', body, signal, fetchImpl = globalThis.fetch, timeoutMs = REQUEST_TIMEOUT_MS, keepalive = false } = {}) {
  const controller = new AbortController();
  const abort = () => controller.abort();
  if (signal?.aborted) abort();
  signal?.addEventListener('abort', abort, { once: true });
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let response;
  try {
    response = await fetchImpl(`${API_BASE}${path}`, {
      method,
      headers: { Accept: 'application/json', ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
      keepalive,
    });
  } catch (error) {
    const timedOut = error?.name === 'AbortError';
    throw new ApiError(messageForError('backend_unreachable', timedOut), { code: 'backend_unreachable' });
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', abort);
  }

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    const code = payload?.error?.code ?? `http_${response.status}`;
    const backendMessage = payload?.error?.message ?? null;
    throw new ApiError(messageForError(code, false, backendMessage), { status: response.status, code });
  }
  return payload;
}

export const getHealth = (options) => apiRequest('/health', options);
export const getCameraStatus = (options) => apiRequest('/camera/status', options);
export const startCamera = (options) => apiRequest('/camera/start', { timeoutMs: CAMERA_CONTROL_TIMEOUT_MS, ...options, method: 'POST' });
export const stopCamera = (options) => apiRequest('/camera/stop', { timeoutMs: CAMERA_CONTROL_TIMEOUT_MS, ...options, method: 'POST' });
export const getLatestRecognition = (options) => apiRequest('/recognition/latest', options);
export const recognizeLandmarks = (hands, frameSequence, options) => apiRequest('/recognition/landmarks', {
  ...options, method: 'POST', body: { hands, frame_sequence: frameSequence },
});

// The live preview is an MJPEG stream of the frames the running camera session already produces. Opening it never
// starts the camera. The attempt number only makes a retry request a fresh stream.
export const cameraStreamUrl = (attempt = 0) => `${API_BASE}/camera/stream?attempt=${attempt}`;
