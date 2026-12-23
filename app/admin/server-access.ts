import { auth } from '@clerk/nextjs/server';
import { clerkConfigured } from '@/lib/clerk-config';

export type AdminAccess = { status: 200; id: string } | { status: 401 | 403 | 502 | 503; detail: string };

/** Backend authorization is authoritative; no private children render until it succeeds. */
export async function getAdminAccess(): Promise<AdminAccess> {
  if (!clerkConfigured) return { status: 503, detail: 'Authentication is not configured.' };
  const session = await auth();
  if (!session.userId) return { status: 401, detail: 'Sign in to access platform administration.' };
  const token = await session.getToken();
  if (!token) return { status: 401, detail: 'Sign in to access platform administration.' };
  const backend = process.env.BACKEND_URL || (!process.env.VERCEL ? 'http://127.0.0.1:8000' : '');
  if (!backend) return { status: 503, detail: 'The administration service is not configured.' };
  try {
    const response = await fetch(new URL('/api/admin/access', backend), { headers: { authorization: `Bearer ${token}`, accept: 'application/json' }, cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(15_000) });
    if (response.status === 401) return { status: 401, detail: 'Your session has expired. Sign in again.' };
    if (response.status === 403) return { status: 403, detail: 'This account does not have platform administrator access.' };
    if (!response.ok) return { status: 503, detail: 'The administration service is temporarily unavailable.' };
    const result = await response.json();
    if (result.is_admin !== true || result.id !== session.userId) return { status: 403, detail: 'Administrator access could not be verified.' };
    return { status: 200, id: result.id };
  } catch { return { status: 502, detail: 'The administration service is temporarily unavailable.' }; }
}
