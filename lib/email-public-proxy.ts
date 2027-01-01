type PublicFlow = 'support' | 'invitation' | 'unsubscribe';
const responseHeaders = { 'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer' };

export async function forwardPublicEmail(request: Request, flow: PublicFlow) {
  const url = new URL(request.url);
  const token = url.searchParams.get('token') || '';
  if (flow !== 'support' && !/^[a-f0-9]{64}$/i.test(token)) return Response.json({ detail: 'This link is invalid.' }, { status: 422, headers: responseHeaders });
  if (flow === 'support' && request.headers.get('origin') !== url.origin) return Response.json({ detail: 'Invalid origin' }, { status: 403, headers: responseHeaders });
  let body: string | undefined;
  if (flow !== 'invitation') {
    const reader = request.body?.getReader();
    const chunks: Uint8Array[] = [];
    let size = 0;
    if (reader) while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > (flow === 'support' ? 8192 : 1024)) { await reader.cancel(); return Response.json({ detail: 'Request too large.' }, { status: 413, headers: responseHeaders }); }
      chunks.push(value);
    }
    if (flow === 'support') {
      try {
        const bytes = new Uint8Array(size);
        let at = 0;
        for (const chunk of chunks) { bytes.set(chunk, at); at += chunk.byteLength; }
        const data = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
        if (!data || Array.isArray(data) || Object.keys(data).some(key => !['email', 'subject', 'message', 'consent', 'website'].includes(key)) || typeof data.email !== 'string' || data.email.length > 254 || typeof data.subject !== 'string' || !data.subject.trim() || data.subject.length > 120 || typeof data.message !== 'string' || !data.message.trim() || data.message.length > 4000 || data.consent !== true || (data.website !== undefined && typeof data.website !== 'string')) throw Error();
        body = JSON.stringify({ email: data.email, subject: data.subject, message: data.message, consent: true, website: data.website || '' });
      } catch { return Response.json({ detail: 'Check your email, subject, message and consent.' }, { status: 422, headers: responseHeaders }); }
    }
  }
  const backend = process.env.BACKEND_URL || (!process.env.VERCEL ? 'http://127.0.0.1:8000' : '');
  if (!backend) return Response.json({ detail: 'Service temporarily unavailable.' }, { status: 503, headers: responseHeaders });
  try {
    const base = new URL(backend);
    if (base.username || base.password || (process.env.VERCEL && base.protocol !== 'https:')) throw Error();
    const target = new URL(flow === 'support' ? '/api/support' : '/api/waitlist/' + flow, base);
    if (flow !== 'support') target.searchParams.set('token', token);
    const response = await fetch(target, {
      method: flow === 'invitation' ? 'GET' : 'POST', headers: { ...(flow === 'support' ? { origin: url.origin, 'content-type': 'application/json' } : {}) },
      body, cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(15_000),
    });
    return new Response(response.body, { status: response.status, headers: { ...responseHeaders, 'Content-Type': response.headers.get('content-type') || 'application/json', ...(response.headers.get('retry-after') ? { 'Retry-After': response.headers.get('retry-after')! } : {}) } });
  } catch { return Response.json({ detail: 'Service temporarily unavailable. Please try again.' }, { status: 502, headers: responseHeaders }); }
}
