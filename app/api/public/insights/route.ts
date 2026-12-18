import type { NextRequest } from 'next/server';

const publicHeaders = {
  'Content-Type': 'application/json',
  'Cache-Control': 'no-store',
  'Referrer-Policy': 'no-referrer',
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, OPTIONS',
  'Access-Control-Expose-Headers': 'Retry-After',
};

export function OPTIONS() {
  return new Response(null, { status: 204, headers: publicHeaders });
}

export async function GET(request: NextRequest) {
  const token = request.nextUrl.searchParams.get('token') || '';
  const days = request.nextUrl.searchParams.get('days') || '7';
  if (!token || token.length > 2048 || !['7', '30', '90'].includes(days)) {
    return Response.json({ detail: 'Provide a public share token and days of 7, 30, or 90' }, { status: 400, headers: publicHeaders });
  }
  const backend = process.env.BACKEND_URL || (!process.env.VERCEL ? 'http://127.0.0.1:8000' : '');
  if (!backend) return Response.json({ detail: 'Sharing is unavailable' }, { status: 503, headers: publicHeaders });
  const url = new URL('/api/public/insights', backend);
  url.searchParams.set('token', token);
  url.searchParams.set('days', days);
  try {
    const response = await fetch(url, { cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(15_000) });
    const headers = new Headers(publicHeaders);
    if (response.headers.has('retry-after')) headers.set('Retry-After', response.headers.get('retry-after')!);
    return new Response(response.body, { status: response.status, headers });
  } catch {
    return Response.json({ detail: 'Insights are temporarily unavailable' }, { status: 502, headers: publicHeaders });
  }
}
