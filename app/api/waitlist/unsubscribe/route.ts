import { forwardPublicEmail } from '@/lib/email-public-proxy';
export async function POST(request: Request) { return forwardPublicEmail(request, 'unsubscribe'); }
