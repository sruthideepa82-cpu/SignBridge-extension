// Owns one camera session. Only normalized landmarks leave the browser; no video is uploaded.
export class BrowserRecognitionSession {
  constructor({ video, createDetector, getUserMedia, predict, onResult, onError }) {
    Object.assign(this, { video, createDetector, getUserMedia, predict, onResult, onError });
    this.controller = new AbortController();
    this.stopped = false;
    this.sequence = 0;
    this.lastVideoTime = -1;
    this.hasHands = null;
    this.handEpoch = 0;
    this.requestPending = false;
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

  tick() {
    try {
      if (this.stopped) return;
      if (this.video.readyState >= 2 && this.video.currentTime !== this.lastVideoTime) {
        this.lastVideoTime = this.video.currentTime;
        // CSS mirrors only the preview. The video pixels and xyz sent to the model
        // stay in input-image coordinates, matching training. Z is wrist-relative,
        // not a camera-distance measurement. Handedness does not select/reorder hands.
        const detected = this.detector.detectForVideo(this.video, performance.now());
        const hands = detected.landmarks.map((hand) => hand.map(({ x, y, z }) => [x, y, z]));
        const sequence = ++this.sequence;
        const hasHands = hands.length > 0;
        const presenceChanged = hasHands !== this.hasHands;
        if (presenceChanged) this.handEpoch += 1;
        this.hasHands = hasHands;
        if (!hasHands) {
          // Clear locally, even while a previous prediction is waiting on the network.
          // Do not classify empty arrays or let an earlier hand's response restore a letter.
          if (presenceChanged) this.onResult({ status: 'no_hand', label: null, confidence: null, frame_sequence: sequence });
        } else if (!this.requestPending) {
          void this.recognize(hands, sequence, this.handEpoch);
        }
      }
      if (!this.stopped) this.timer = setTimeout(() => void this.tick(), 200);
    } catch (error) {
      if (!this.stopped) this.fail(error);
    }
  }

  async recognize(hands, sequence, epoch) {
    this.requestPending = true;
    try {
      // One request in flight; detection continues independently, with no frame queue.
      const result = await this.predict(hands, sequence, { signal: this.controller.signal });
      if (!this.stopped && epoch === this.handEpoch) this.onResult(result);
    } catch (error) {
      if (!this.stopped && epoch === this.handEpoch) this.fail(error);
    } finally {
      this.requestPending = false;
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
