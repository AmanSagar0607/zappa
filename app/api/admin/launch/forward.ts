import { auth } from '@clerk/nextjs/server';
export async function forward(request: Request, path: string, write = false) {
  const headers = { 'Cache-Control': 'private, no-store' };
  if (write && request.headers.get('origin') !== new URL(request.url).origin) return Response.json({ detail: 'Invalid origin' }, { status: 403, headers });
  const session = await auth(); const token = session.userId ? await session.getToken() : null;
  if (!token) return Response.json({ detail: 'Sign in required' }, { status: 401, headers });
  const backend = process.env.BACKEND_URL;
  if (!backend) return Response.json({ detail: 'Backend unavailable' }, { status: 503, headers });
  let body: string | undefined;
  if (write) {
    const reader = request.body?.getReader(); const decoder = new TextDecoder();
    let raw = '', size = 0;
    if (reader) while (true) { const chunk = await reader.read(); if (chunk.done) break; size += chunk.value.byteLength; if (size > (path === 'business' ? 4096 : 1024)) { await reader.cancel(); return Response.json({ detail: 'Request too large' }, { status: 413, headers }); } raw += decoder.decode(chunk.value, { stream: true }); }
    raw += decoder.decode();
    try {
      const data = JSON.parse(raw);
      if (path === 'business') {
        const bounds: Record<string, [number, number]> = { brand_name: [1, 100], legal_operator: [1, 200], postal_address: [0, 1000], privacy_email: [3, 254], support_email: [3, 254] };
        if (!data || Array.isArray(data) || Object.keys(data).length !== 5 || Object.keys(data).some(key => !Object.hasOwn(bounds, key))) throw Error();
        for (const [key, [min, max]] of Object.entries(bounds)) {
          const value = data[key];
          if (typeof value !== 'string' || value.trim().length < min || value.length > max || (key === 'postal_address' ? /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/ : /[\x00-\x1f\x7f]/).test(value)) throw Error();
          if (key.endsWith('_email') && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) throw Error();
        }
      } else if (!data || typeof data.waitlist_enabled !== 'boolean' || Object.keys(data).length !== 1) throw Error();
      body = JSON.stringify(data);
    } catch { return Response.json({ detail: path === 'business' ? 'Expected complete valid business identity' : 'Expected waitlist_enabled boolean' }, { status: 422, headers }); }
  }
  try { const url = new URL('/api/admin/launch/' + path, backend); if (!write) url.search = new URL(request.url).search; const response = await fetch(url, { method: write ? 'PATCH' : 'GET', headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json', ...(write ? { origin: new URL(request.url).origin } : {}) }, body, cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(15000) }); return new Response(response.body, { status: response.status, headers: { ...headers, 'Content-Type': 'application/json' } }); } catch { return Response.json({ detail: 'Service unavailable' }, { status: 502, headers }); }
}
