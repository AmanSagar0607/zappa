import { forwardPublicEmail } from '@/lib/email-public-proxy';
export async function GET(request: Request) { return forwardPublicEmail(request, 'invitation'); }
