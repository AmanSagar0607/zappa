import { forwardEmailAdmin } from './forward';
export async function GET(request: Request) { return forwardEmailAdmin(request, 'emails'); }
