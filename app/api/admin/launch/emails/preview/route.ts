import { forwardEmailAdmin } from '../forward';
export async function POST(request: Request) { return forwardEmailAdmin(request, 'emails/preview', true); }
