import { afterEach, describe, expect, it, vi } from 'vitest';
import { BrowserRecognitionSession } from './session.js';

const deferred = () => {
  let resolve;
  const promise = new Promise((done) => { resolve = done; });
  return { promise, resolve };
};

function setup(overrides = {}) {
  const track = { stop: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn() };
  const stream = { getTracks: () => [track] };
  const video = { play: vi.fn().mockResolvedValue(), srcObject: null, currentTime: 1, readyState: 2 };
  const detector = { close: vi.fn(), detectForVideo: vi.fn().mockReturnValue({ landmarks: [[{ x: 0.1, y: 0.2, z: 0.3 }]] }) };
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
    expect(options.predict).toHaveBeenCalledWith([[[0.1, 0.2, 0.3]]], 1, expect.objectContaining({ signal: expect.any(AbortSignal) }));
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
});
