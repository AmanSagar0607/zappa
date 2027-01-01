import { clerkMiddleware } from '@clerk/nextjs/server';
import { NextResponse, type NextFetchEvent, type NextRequest } from 'next/server';
import { clerkConfigured } from './lib/clerk-config';
import { createNextCrawlerProxy } from '@aman-sagar06077/zappa-analytics/next-crawler';

// Optional telemetry must never interrupt authentication or page responses.
const collectCrawlerRequest = (() => {
  try {
    return createNextCrawlerProxy({
      projectId: process.env.ZAPPA_PROJECT_ID || process.env.NEXT_PUBLIC_ZAPPA_PROJECT_ID,
      crawlerKey: process.env.ZAPPA_CRAWLER_KEY,
      onDiagnostic: ({ code, statusCode }) => console.warn('[Zappa crawler]', code, statusCode ?? ''),
    });
  } catch {
    console.warn('[Zappa crawler]', 'invalid_configuration');
    return () => false;
  }
})();

const publicApiPaths = new Set(['/api/events', '/api/ai-crawlers', '/api/waitlist', '/api/waitlist/invitation', '/api/waitlist/unsubscribe', '/api/support', '/api/clerk-webhook', '/api/launch-mode']);

function isPublicApiPath(pathname: string) {
  return publicApiPaths.has(pathname) || pathname === '/api/public/insights' || pathname.startsWith('/api/payment-webhooks/');
}

function isProtectedPage(pathname: string) {
  return pathname === '/dashboard' || pathname.startsWith('/dashboard/') || pathname === '/account' || pathname.startsWith('/account/') || pathname === '/admin' || pathname.startsWith('/admin/');
}

function isProtectedApi(pathname: string) {
  return pathname.startsWith('/api/') && !isPublicApiPath(pathname);
}

async function launchRedirect(request: NextRequest) {
  const path = request.nextUrl.pathname;
  if (path === '/waitlist' || path === '/waitlist/preferences' || path === '/early-access' || path === '/support' || path.startsWith('/sign-in') || path.startsWith('/api/') || path.startsWith('/admin') || path.startsWith('/_next/') || /\.[a-z0-9]+$/i.test(path)) return;
  const backend = process.env.BACKEND_URL;
  if (!backend) return;
  try {
    const response = await fetch(new URL('/api/launch-mode', backend), { cache: 'no-store', signal: AbortSignal.timeout(2000) });
    if (response.ok && (await response.json()).waitlist_enabled === true) {
      const url = request.nextUrl.clone(); url.pathname = '/waitlist'; url.search = '';
      return NextResponse.redirect(url);
    }
  } catch { /* Public pages remain available if launch configuration is unavailable. */ }
}

const clerkProxy = clerkConfigured
  ? clerkMiddleware(async (auth, request) => {
      const pathname = request.nextUrl.pathname;
      if (process.env.BACKEND_URL && !pathname.startsWith('/api/')) { const session = await auth(); if (!session.userId) { const redirect = await launchRedirect(request); if (redirect) return redirect; } }
      // Admin handlers perform their own JWT check and preserve explicit 401/403
      // responses instead of Clerk's concealment response for anonymous APIs.
      const adminApi = pathname === '/api/admin' || pathname.startsWith('/api/admin/');
      if (isProtectedPage(pathname) || (isProtectedApi(pathname) && !adminApi)) await auth.protect();
    }, {
      // Keep Clerk's edge check aligned with the API's `azp` allowlist. Without
      // this, requests from the production app can be rejected before the rewrite
      // forwards them to the backend.
      authorizedParties: [
        'https://www.zappa.in',
        'https://zappa.in',
        'http://localhost:3000',
      ],
    })
  : null;

export default function proxy(request: NextRequest, event: NextFetchEvent) {
  const pathname = request.nextUrl.pathname;
  if (!pathname.startsWith('/api/') && !isProtectedPage(pathname)) {
    collectCrawlerRequest(request, event);
  }
  if (clerkProxy) return clerkProxy(request, event);

  if (isProtectedApi(pathname)) {
    return NextResponse.json({ error: 'Authentication is not configured for this environment.' }, { status: 503 });
  }
  if (isProtectedPage(pathname)) {
    const signInUrl = request.nextUrl.clone();
    signInUrl.pathname = '/sign-in';
    signInUrl.search = '';
    return NextResponse.redirect(signInUrl);
  }
  if (process.env.BACKEND_URL) return launchRedirect(request).then(redirect => redirect || NextResponse.next());
  return NextResponse.next();
}

export const config = {
  matcher: [
    '/dashboard(.*)',
    '/account(.*)',
    '/admin(.*)',
    '/api(.*)',
    '/((?!api(?:/|$)|_next(?:/|$)|.*\\.(?:avif|bmp|css|gif|ico|jpe?g|js|map|mjs|png|svg|webp|woff2?|ttf|eot|pdf|zip|xml|txt|webmanifest)$).*)',
  ],
};
