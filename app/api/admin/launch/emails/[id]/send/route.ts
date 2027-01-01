import { forwardEmailAdmin } from '../../forward';
export async function POST(request: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params;
  return forwardEmailAdmin(request, `emails/${id}/send`, true);
}
