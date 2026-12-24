import { forward } from '../forward';
export function GET(request: Request) { return forward(request, 'settings'); }
export function PATCH(request: Request) { return forward(request, 'settings', true); }
