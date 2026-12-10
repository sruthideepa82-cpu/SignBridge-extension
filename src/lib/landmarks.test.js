import { expect, it, vi } from 'vitest';
import { recognizeLandmarks } from './apiClient.js';
import { API_BASE } from './config.js';

it('posts landmarks using the browser recognition contract', async () => {
  const fetchImpl = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: 'no_hand' }) });
  await recognizeLandmarks([], 7, { fetchImpl });
  expect(fetchImpl).toHaveBeenCalledWith(`${API_BASE}/recognition/landmarks`, expect.objectContaining({
    method: 'POST',
    headers: expect.objectContaining({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ hands: [], frame_sequence: 7 }),
  }));
});
