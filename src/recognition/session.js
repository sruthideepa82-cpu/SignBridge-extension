// Owns one camera session. Only normalized landmarks leave the browser; no video is uploaded.
export class BrowserRecognitionSession {
  constructor({ video, createDetector, getUserMedia, predict, onResult, onError }) {
    Object.assign(this, { video, createDetector, getUserMedia, predict, onResult, onError });
    this.controller = new AbortController();
    this.stopped = false;
    this.sequence = 0;
    this.lastVideoTime = -1;
  }

  async start() {
    try {
      const detector = await this.createDetector();
      if (this.stopped) { detector.close(); return; }
      this.detector = detector;
      const stream = await this.getUserMedia({ audio: false, video: { width: { ideal: 640 }, height: { ideal: 480 } } });
      if (this.stopped) { stream.getTracks().forEach((track) => track.stop()); return; }
      this.stream = stream;
      this.onEnded = () => this.fail(new Error('Camera disconnected or permission was revoked. Start again to retry.'));
      stream.getTracks().forEach((track) => track.addEventListener('ended', this.onEnded));
      this.video.srcObject = stream;
      await this.video.play();
      if (!this.stopped) void this.tick();
    } catch (error) {
      if (!this.stopped) { this.stop(); throw error; }
    }
  }

  async tick() {
    try {
      if (this.stopped) return;
      if (this.video.readyState >= 2 && this.video.currentTime !== this.lastVideoTime) {
        this.lastVideoTime = this.video.currentTime;
        const detected = this.detector.detectForVideo(this.video, performance.now());
        const hands = detected.landmarks.map((hand) => hand.map(({ x, y, z }) => [x, y, z]));
        // One request in flight; no queue of stale camera frames.
        const result = await this.predict(hands, ++this.sequence, { signal: this.controller.signal });
        if (!this.stopped) this.onResult(result);
      }
      if (!this.stopped) this.timer = setTimeout(() => void this.tick(), 200);
    } catch (error) {
      if (!this.stopped) this.fail(error);
    }
  }

  fail(error) {
    this.stop();
    this.onError(error);
  }

  stop() {
    this.stopped = true;
    this.controller.abort();
    clearTimeout(this.timer);
    this.stream?.getTracks().forEach((track) => {
      track.removeEventListener('ended', this.onEnded);
      track.stop();
    });
    this.stream = null;
    this.detector?.close();
    this.detector = null;
    this.video.srcObject = null;
  }
}
