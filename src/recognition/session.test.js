import { afterEach, describe, expect, it, vi } from 'vitest';
import { BrowserRecognitionSession } from './session.js';
import { interpretRecognition } from '../lib/recognition.js';
import { readFileSync } from 'node:fs';

const previewStyles = readFileSync('src/recognition/styles.css', 'utf8');

// Synthetic normalized image landmarks. Not a recording or evidence of physical-camera accuracy.
const sampleHand = (x = 0.3, scale = 1) => Array.from({ length: 21 }, (_, i) => ({
  x: x + scale * i * 0.005, y: 0.6 - scale * i * 0.01, z: -scale * i * 0.002,
}));
const xyz = (hand) => hand.map(({ x, y, z }) => [x, y, z]);

const deferred = () => {
  let resolve;
  let reject;
  const promise = new Promise((done, fail) => { resolve = done; reject = fail; });
  return { promise, resolve, reject };
};

function setup(overrides = {}) {
  const track = { stop: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn() };
  const stream = { getTracks: () => [track] };
  const video = { play: vi.fn().mockResolvedValue(), srcObject: null, currentTime: 1, readyState: 2 };
  const detector = { close: vi.fn(), detectForVideo: vi.fn().mockReturnValue({ landmarks: [sampleHand()] }) };
  const options = {
    video,
    createDetector: vi.fn().mockResolvedValue(detector),
    getUserMedia: vi.fn().mockResolvedValue(stream),
    predict: vi.fn().mockResolvedValue({ status: 'no_hand' }),
    onResult: vi.fn(), onError: vi.fn(),
    ...overrides,
  };
  return { track, stream, video, detector, options, session: new BrowserRecognitionSession(options) };
}

afterEach(() => { vi.useRealTimers(); });

describe('browser recognition session', () => {
  it('requests video only and transmits coordinates, not images', async () => {
    vi.useFakeTimers();
    const { session, options, track, detector, video } = setup();
    await session.start();
    expect(options.getUserMedia).toHaveBeenCalledWith(expect.objectContaining({ audio: false }));
    expect(options.predict).toHaveBeenCalledWith([xyz(sampleHand())], 1, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    session.stop();
    expect(track.stop).toHaveBeenCalledOnce();
    expect(detector.close).toHaveBeenCalledOnce();
    expect(video.srcObject).toBeNull();
  });

  it('releases a detector that finishes loading after stop', async () => {
    const loading = deferred();
    const { session, detector, options } = setup({ createDetector: () => loading.promise });
    const starting = session.start();
    session.stop();
    loading.resolve(detector);
    await starting;
    expect(detector.close).toHaveBeenCalledOnce();
    expect(options.getUserMedia).not.toHaveBeenCalled();
  });

  it('releases camera permission granted after stop', async () => {
    const permission = deferred();
    const { session, stream, track, video } = setup({ getUserMedia: () => permission.promise });
    const starting = session.start();
    await Promise.resolve();
    session.stop();
    permission.resolve(stream);
    await starting;
    expect(track.stop).toHaveBeenCalledOnce();
    expect(video.srcObject).toBeNull();
  });

  it('aborts an in-flight request and ignores its late result', async () => {
    const request = deferred();
    const { session, options } = setup({ predict: vi.fn(() => request.promise) });
    await session.start();
    session.stop();
    expect(options.predict.mock.calls[0][2].signal.aborted).toBe(true);
    request.resolve({ status: 'recognized', label: 'A' });
    await Promise.resolve();
    expect(options.onResult).not.toHaveBeenCalled();
  });

  it('does not overlap requests or repeatedly classify the same frame', async () => {
    vi.useFakeTimers();
    const request = deferred();
    const { session, options, video } = setup({ predict: vi.fn(() => request.promise) });
    await session.start();
    await vi.advanceTimersByTimeAsync(2000);
    expect(options.predict).toHaveBeenCalledTimes(1);
    request.resolve({ status: 'no_hand' });
    await vi.advanceTimersByTimeAsync(1000);
    expect(options.predict).toHaveBeenCalledTimes(1);
    video.currentTime = 2;
    await vi.advanceTimersByTimeAsync(200);
    expect(options.predict).toHaveBeenCalledTimes(2);
    session.stop();
  });

  it('stops capture on backend failure', async () => {
    const error = new Error('Backend offline');
    const { session, options, track } = setup({ predict: vi.fn().mockRejectedValue(error) });
    await session.start();
    await Promise.resolve();
    expect(track.stop).toHaveBeenCalledOnce();
    expect(options.onError).toHaveBeenCalledWith(error);
  });

  it('releases the detector when camera permission is denied', async () => {
    const { session, detector } = setup({ getUserMedia: vi.fn().mockRejectedValue(new Error('Permission denied')) });
    await expect(session.start()).rejects.toThrow('Permission denied');
    expect(detector.close).toHaveBeenCalledOnce();
  });

  it('stops when the camera track ends', async () => {
    vi.useFakeTimers();
    const { session, track, options } = setup();
    await session.start();
    track.addEventListener.mock.calls[0][1]();
    expect(session.stopped).toBe(true);
    expect(options.onError).toHaveBeenCalledWith(expect.objectContaining({ message: expect.stringContaining('Camera disconnected') }));
  });

  it('clears the letter and confidence locally without sending empty hands', async () => {
    vi.useFakeTimers();
    const { session, options, detector, video } = setup({
      predict: vi.fn().mockResolvedValue({ status: 'recognized', label: 'A', confidence: 0.9 }),
    });
    await session.start();
    expect(interpretRecognition(options.onResult.mock.lastCall[0]).letter).toBe('A');
    detector.detectForVideo.mockReturnValue({ landmarks: [] });
    video.currentTime = 2;
    await vi.advanceTimersByTimeAsync(200);
    const cleared = options.onResult.mock.lastCall[0];
    expect(cleared).toMatchObject({ status: 'no_hand', label: null, confidence: null });
    expect(interpretRecognition(cleared)).toMatchObject({ letter: null, confidence: null });
    video.currentTime = 3;
    await vi.advanceTimersByTimeAsync(200);
    expect(options.predict).toHaveBeenCalledTimes(1);
    session.stop();
  });

  it('continues detection while prediction is pending, ignores stale results, and resumes', async () => {
    vi.useFakeTimers();
    const request = deferred();
    const predict = vi.fn().mockImplementationOnce(() => request.promise)
      .mockResolvedValue({ status: 'recognized', label: 'B', confidence: 0.8 });
    const { session, detector, video, options } = setup({ predict });
    await session.start();
    detector.detectForVideo.mockReturnValue({ landmarks: [] });
    video.currentTime = 2;
    await vi.advanceTimersByTimeAsync(200);
    expect(options.onResult).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'no_hand' }));
    // A reappearing hand must not receive the preceding hand's prediction.
    detector.detectForVideo.mockReturnValue({ landmarks: [sampleHand()] });
    video.currentTime = 3;
    await vi.advanceTimersByTimeAsync(200);
    expect(predict).toHaveBeenCalledTimes(1);
    request.resolve({ status: 'recognized', label: 'A', confidence: 0.99 });
    await Promise.resolve();
    expect(options.onResult).toHaveBeenCalledTimes(1);
    video.currentTime = 4;
    await vi.advanceTimersByTimeAsync(200);
    expect(predict).toHaveBeenCalledTimes(2);
    expect(options.onResult).toHaveBeenLastCalledWith(expect.objectContaining({ label: 'B' }));
    session.stop();
  });

  it('does not request recognition while the first frames have no hands', async () => {
    vi.useFakeTimers();
    const { session, options, detector, video } = setup();
    detector.detectForVideo.mockReturnValue({ landmarks: [] });
    await session.start();
    video.currentTime = 2;
    await vi.advanceTimersByTimeAsync(200);
    expect(options.predict).not.toHaveBeenCalled();
    expect(options.onResult).toHaveBeenCalledOnce();
    session.stop();
  });

  it('does not restore a stale letter or stop local detection when an old request fails after hand loss', async () => {
    vi.useFakeTimers();
    const request = deferred();
    const { session, options, detector, video } = setup({ predict: vi.fn(() => request.promise) });
    await session.start();
    detector.detectForVideo.mockReturnValue({ landmarks: [] });
    video.currentTime = 2;
    await vi.advanceTimersByTimeAsync(200);
    request.reject(new Error('Old request failed'));
    await Promise.resolve();
    expect(options.onError).not.toHaveBeenCalled();
    expect(session.stopped).toBe(false);
    expect(options.onResult).toHaveBeenCalledOnce();
    expect(options.onResult).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'no_hand', confidence: null }));
    session.stop();
  });

  it.each([
    ['left to right in the input image', 0.2, 0.6],
    ['right to left in the input image', 0.6, 0.2],
  ])('preserves raw coordinates when moving %s', async (_name, from, to) => {
    vi.useFakeTimers();
    const { session, options, detector, video } = setup();
    detector.detectForVideo.mockReturnValue({ landmarks: [sampleHand(from)] });
    await session.start();
    detector.detectForVideo.mockReturnValue({ landmarks: [sampleHand(to)] });
    video.currentTime = 2;
    await vi.advanceTimersByTimeAsync(200);
    expect(options.predict.mock.calls.map(([hands]) => hands[0][0][0])).toEqual([from, to]);
    expect(options.predict.mock.calls[1][0][0].flat()).toHaveLength(63);
    session.stop();
  });

  it.each(['Left', 'Right'])('does not reinterpret anatomical %s labels as screen position or model features', async (side) => {
    vi.useFakeTimers();
    const { session, options, detector } = setup();
    const detection = {
      landmarks: [sampleHand(0.7), sampleHand(0.1)],
      handedness: [[{ categoryName: side }], [{ categoryName: side === 'Left' ? 'Right' : 'Left' }]],
      // Deliberately different: world coordinates must not replace normalized image xyz.
      worldLandmarks: [sampleHand(8), sampleHand(9)],
    };
    detector.detectForVideo.mockReturnValue(detection);
    await session.start();
    expect(options.predict.mock.calls[0][0]).toEqual(detection.landmarks.map(xyz));
    expect(detection.handedness[0][0].categoryName).toBe(side);
    session.stop();
  });

  it.each([
    ['towards', 1, 1.5],
    ['away from', 1.5, 1],
  ])('preserves Z sign/order for synthetic scale changes representing movement %s the camera', async (_name, from, to) => {
    vi.useFakeTimers();
    const { session, options, detector, video } = setup();
    detector.detectForVideo.mockReturnValue({ landmarks: [sampleHand(0.3, from)] });
    await session.start();
    detector.detectForVideo.mockReturnValue({ landmarks: [sampleHand(0.3, to)] });
    video.currentTime = 2;
    await vi.advanceTimersByTimeAsync(200);
    const sent = options.predict.mock.calls.map(([hands]) => hands[0]);
    expect(sent).toEqual([xyz(sampleHand(0.3, from)), xyz(sampleHand(0.3, to))]);
    expect(sent[1][8][2]).toBeLessThan(0); // Relative fingertip depth is not flipped.
    expect(sent[1][0][2]).toBeCloseTo(0); // Wrist is still the depth origin, not a range sensor.
    session.stop();
  });

  it('keeps both the preview and detector input unmirrored', async () => {
    vi.useFakeTimers();
    const { session, detector, video } = setup();
    await session.start();
    expect(previewStyles).toMatch(/\.browser-recognition video\s*\{[^}]*transform:\s*none/);
    expect(previewStyles).not.toMatch(/scaleX\(-1\)/);
    expect(detector.detectForVideo).toHaveBeenCalledWith(video, expect.any(Number));
    session.stop();
  });
});
