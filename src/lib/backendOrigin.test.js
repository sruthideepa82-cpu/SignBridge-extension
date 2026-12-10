import { describe, expect, it } from 'vitest';
import { validateBackendOrigin } from './backendOrigin.js';

describe('backend origin', () => {
  it.each(['http://127.0.0.1:8000', 'http://localhost:8000', 'https://api.example.com'])('accepts %s', (origin) => {
    expect(validateBackendOrigin(`${origin}/`)).toBe(origin);
  });
  it.each(['http://api.example.com', 'https://user:password@example.com', 'https://example.com/api', 'https://example.com/?key=secret', 'https://example.com/#fragment', 'file:///tmp/backend'])('rejects %s', (origin) => {
    expect(() => validateBackendOrigin(origin)).toThrow();
  });
});
