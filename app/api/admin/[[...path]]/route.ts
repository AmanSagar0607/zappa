import { auth } from '@clerk/nextjs/server';
import type { NextRequest } from 'next/server';

type Context = { params: Promise<{ path?: string[] }> };
const privateHeaders = { 'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer' };

export async function GET(request: NextRequest, context: Context) {
  const session = await auth();
  if (!session.userId) return Response.json({ detail: 'Sign in required' }, { status: 401, headers: privateHeaders });
  const token = await session.getToken();
  if (!token) return Response.json({ detail: 'Sign in required' }, { status: 401, headers: privateHeaders });
  const backend = process.env.BACKEND_URL || (!process.env.VERCEL ? 'http://127.0.0.1:8000' : '');
  if (!backend) return Response.json({ detail: 'Administration service is not configured' }, { status: 503, headers: privateHeaders });
  const { path = [] } = await context.params;
  if (!path.length || path.length > 2 || path.some(segment => !segment || segment === '.' || segment === '..' || /[/\\\u0000-\u001f]/.test(segment))) return Response.json({ detail: 'Invalid admin path' }, { status: 400, headers: privateHeaders });
  try {
    const url = new URL(`/api/admin/${path.map(encodeURIComponent).join('/')}`, backend);
    url.search = request.nextUrl.search;
    const upstream = await fetch(url, { headers: { authorization: `Bearer ${token}`, accept: request.headers.get('accept') || 'application/json' }, cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(30_000) });
    const headers = new Headers(privateHeaders);
    for (const key of ['content-type', 'content-disposition', 'retry-after']) { const value = upstream.headers.get(key); if (value) headers.set(key, value); }
    return new Response(upstream.body, { status: upstream.status, headers });
  } catch { return Response.json({ detail: 'Administration service is temporarily unavailable' }, { status: 502, headers: privateHeaders }); }
}
