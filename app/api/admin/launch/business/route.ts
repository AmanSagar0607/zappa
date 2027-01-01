import { forward } from '../forward';
export function GET(request: Request) { return forward(request, 'business'); }
export function PATCH(request: Request) { return forward(request, 'business', true); }
