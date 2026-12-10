import { cp, mkdir, readFile, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';

// Bundle runtime assets locally: MV3 must not execute scripts from a CDN.
const destination = new URL('../public/vision/', import.meta.url);
await mkdir(destination, { recursive: true });
await cp(new URL('../node_modules/@mediapipe/tasks-vision/wasm/', import.meta.url), new URL('wasm/', destination), { recursive: true });
const model = new URL('hand_landmarker.task', destination);
const expectedHash = 'fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1';
const verify = (bytes) => createHash('sha256').update(bytes).digest('hex') === expectedHash;
let cached = false;
try {
  cached = verify(await readFile(model));
} catch {
  // No cached model yet.
}
if (!cached) {
  const response = await fetch('https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task');
  if (!response.ok) throw new Error(`Hand model download failed: ${response.status}`);
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (!verify(bytes)) throw new Error('Hand model checksum mismatch. Refusing to bundle it.');
  await writeFile(model, bytes);
}
