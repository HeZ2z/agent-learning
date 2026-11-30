import { afterEach, expect, it, vi } from 'vitest';
import { getConfiguredApiBaseUrl } from '../env';
import { fetchHealthStatus } from './health';

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

it('defaults the health client to /api/v1', () => {
  expect(getConfiguredApiBaseUrl()).toBe('/api/v1');
});

it('honors VITE_API_BASE_URL overrides', () => {
  vi.stubEnv('VITE_API_BASE_URL', 'https://example.com/api/');

  expect(getConfiguredApiBaseUrl()).toBe('https://example.com/api');
});

it('requests the backend health endpoint from the configured base', async () => {
  const fetchMock = vi.fn(async () => ({
    ok: true,
    json: async () => ({ status: 'ok' }),
  }));
  vi.stubGlobal('fetch', fetchMock);

  await expect(fetchHealthStatus({})).resolves.toEqual({
    data: { status: 'ok' },
    error: null,
  });
  expect(fetchMock).toHaveBeenCalledWith(
    '/api/v1/health',
    expect.objectContaining({
      method: 'GET',
      headers: { Accept: 'application/json' },
    }),
  );
});

it('returns an error result when the health endpoint returns a non-success status', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({
      ok: false,
      status: 500,
      json: async () => ({ status: 'error' }),
    })),
  );

  await expect(fetchHealthStatus({})).resolves.toEqual({
    data: null,
    error: {
      message: '健康检查失败，HTTP 500',
      status: 500,
    },
  });
});

it('returns an error result for network failures from the health endpoint', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => {
      throw new Error('network down');
    }),
  );

  await expect(fetchHealthStatus({})).resolves.toEqual({
    data: null,
    error: {
      message: 'network down',
    },
  });
});
