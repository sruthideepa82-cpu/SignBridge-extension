import { StrictMode, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { BACKEND_ORIGIN } from '../lib/config.js';
import { recognizeLandmarks } from '../lib/apiClient.js';
import { EXPERIMENTAL_LABEL, NOT_A_TRANSLATION, interpretRecognition } from '../lib/recognition.js';
import { createDetector } from './detector.js';
import { BrowserRecognitionSession } from './session.js';
import '../styles/tokens.css';
import '../popup/styles.css';
import './styles.css';

function RecognitionWindow() {
  const video = useRef(null);
  const session = useRef(null);
  const [consent, setConsent] = useState(false);
  const [state, setState] = useState('off');
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const shown = interpretRecognition(result ?? { status: 'camera_off' });

  const stop = () => {
    session.current?.stop();
    session.current = null;
    setState('off');
    setResult(null);
  };

  useEffect(() => {
    const cleanup = () => { session.current?.stop(); session.current = null; };
    window.addEventListener('pagehide', cleanup);
    return () => { window.removeEventListener('pagehide', cleanup); cleanup(); };
  }, []);

  const start = async () => {
    if (session.current) return;
    setError('');
    setState('starting');
    const current = new BrowserRecognitionSession({
      video: video.current,
      createDetector,
      getUserMedia: (constraints) => navigator.mediaDevices.getUserMedia(constraints),
      predict: recognizeLandmarks,
      onResult: setResult,
      onError: (failure) => { stop(); setError(failure.message); },
    });
    session.current = current;
    try {
      await current.start();
      if (session.current === current && !current.stopped) setState('running');
    } catch (failure) {
      if (session.current !== current) return;
      stop();
      setError(failure.name === 'NotAllowedError'
        ? 'Camera permission was denied. Allow camera access for this extension and retry.'
        : failure.message || 'Could not start the camera. Close other camera applications and retry.');
    }
  };

  return <main className="popup browser-recognition">
    <header><h1>Browser recognition</h1><p>{EXPERIMENTAL_LABEL}</p></header>
    <section className="card panel-stack">
      <p>The camera runs in this extension window. Raw video stays on your device. Hand landmarks are sent to <code>{BACKEND_ORIGIN}</code> for letter recognition.</p>
      <p>No microphone is used. Closing this window stops the camera. Meet may need to release the camera first.</p>
      <p>The preview is a mirror; model coordinates are not mirrored. Landmark Z describes depth relative to the wrist, not how far your hand is from the camera.</p>
      <label><input type="checkbox" checked={consent} disabled={state !== 'off'} onChange={(event) => setConsent(event.target.checked)} /> I agree to camera capture and sending hand landmarks to this backend.</label>
      <video ref={video} muted playsInline aria-label="Local camera preview" />
      <p role="status">{state === 'starting' ? 'Loading local hand detector / waiting for camera permission…' : state === 'running' ? 'Camera on — sending hand landmarks' : 'Camera off'}</p>
      <div className="control-row">
        <button className="button primary" onClick={start} disabled={!consent || state !== 'off'}>Start browser camera</button>
        <button className="button ghost" onClick={stop} disabled={state === 'off'}>Stop camera</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
    </section>
    <section className="card" aria-live="polite">
      <h2>Recognised letter: {shown.letter ?? '–'}</h2>
      <p>{state === 'off' ? 'Start the browser camera to recognize supported letters.' : shown.detail}</p>
      <p>{NOT_A_TRANSLATION}</p>
    </section>
  </main>;
}

createRoot(document.getElementById('root')).render(<StrictMode><RecognitionWindow /></StrictMode>);
