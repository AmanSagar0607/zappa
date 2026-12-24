import { classifyCrawler } from './classifier.mjs';

const excluded = /(?:^\/_next\/|^\/api\/|\.(?:avif|css|gif|ico|jpe?g|js|map|png|svg|webp|woff2?|xml|txt|pdf)$)/i;

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const ua = request.headers.get('user-agent') || '';
    const tracked = ['amansagar.in', 'www.amansagar.in'].includes(url.hostname)
      && ['GET', 'HEAD'].includes(request.method) && !excluded.test(url.pathname)
      && classifyCrawler(ua);
    // A route's origin fetch bypasses this Worker. Do not follow redirects:
    // the collector must record the status actually returned to this client.
    const response = env.ORIGIN
      ? await env.ORIGIN.fetch(request, { redirect: 'manual' })
      : await fetch(request, { redirect: 'manual' });
    if (tracked && env.CRAWLER_API_KEY) {
      const payload = { projectId: env.ZAPPA_PROJECT_ID, requests: [{
        requestId: crypto.randomUUID(), requestedAt: new Date().toISOString(),
        hostname: url.hostname, path: url.pathname, method: request.method,
        userAgent: ua.slice(0, 1024), statusCode: response.status,
      }] };
      ctx.waitUntil((async () => {
        try {
          const result = await env.ZAPPA_API.fetch('https://crease-api.amansagar0307.workers.dev/api/ai-crawlers', {
            method: 'POST', headers: { 'Content-Type': 'application/json',
              Authorization: 'Bearer ' + env.CRAWLER_API_KEY, Origin: url.origin },
            body: JSON.stringify(payload), signal: AbortSignal.timeout(10000), redirect: 'manual',
          });
          if (!result.ok) console.warn('crawler_delivery_failed', result.status);
          await result.body?.cancel();
        } catch { console.warn('crawler_delivery_failed', 'transport'); }
      })());
    }
    return response;
  },
};
