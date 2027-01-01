import { auth } from '@clerk/nextjs/server';

const headers = { 'Cache-Control': 'private, no-store' };
const campaignPath = /^emails\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/send$/i;

async function readBody(request: Request, maximum: number) {
  const reader = request.body?.getReader();
  const chunks: Uint8Array[] = [];
  let length = 0;
  if (reader) while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    length += value.byteLength;
    if (length > maximum) { await reader.cancel(); return null; }
    chunks.push(value);
  }
  const bytes = new Uint8Array(length);
  let at = 0;
  for (const chunk of chunks) { bytes.set(chunk, at); at += chunk.byteLength; }
  return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
}

export async function forwardEmailAdmin(request: Request, path: string, write = false) {
  if ((!write && path !== 'emails') || (write && path !== 'emails/preview' && !campaignPath.test(path))) return Response.json({ detail: 'Not found' }, { status: 404, headers });
  const origin = new URL(request.url).origin;
  if (write && request.headers.get('origin') !== origin) return Response.json({ detail: 'Invalid origin' }, { status: 403, headers });
  const session = await auth();
  const token = session.userId ? await session.getToken() : null;
  if (!token) return Response.json({ detail: 'Sign in required' }, { status: 401, headers });
  const backend = process.env.BACKEND_URL;
  if (!backend) return Response.json({ detail: 'Backend unavailable' }, { status: 503, headers });
  let body: string | undefined;
  if (write) {
    try {
      const raw = await readBody(request, 8192);
      if (raw === null) return Response.json({ detail: 'Request too large' }, { status: 413, headers });
      const data = JSON.parse(raw);
      if (!data || Array.isArray(data) || typeof data !== 'object') throw Error();
      if (path === 'emails/preview') {
        if (Object.keys(data).some(key => !['kind', 'limit'].includes(key)) || !['early_access', 'launch', 'position_update'].includes(data.kind) || !Number.isInteger(data.limit) || data.limit < 1 || data.limit > 100) throw Error();
        body = JSON.stringify({ kind: data.kind, limit: data.limit });
      } else {
        if (Object.keys(data).length !== 1 || data.confirm !== true) throw Error();
        body = JSON.stringify({ confirm: true });
      }
    } catch { return Response.json({ detail: 'Invalid email request' }, { status: 422, headers }); }
  }
  try {
    const base = new URL(backend);
    if (base.username || base.password || (process.env.VERCEL && base.protocol !== 'https:')) throw Error();
    const response = await fetch(new URL('/api/admin/launch/' + path, base), {
      method: write ? 'POST' : 'GET', headers: { authorization: `Bearer ${token}`, ...(write ? { 'content-type': 'application/json', origin } : {}) },
      body, cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(15_000),
    });
    return new Response(response.body, { status: response.status, headers: { ...headers, 'Content-Type': response.headers.get('content-type') || 'application/json' } });
  } catch { return Response.json({ detail: 'Email service unavailable' }, { status: 502, headers }); }
}
