import { Suspense } from 'react';
import AdminDataPage, { AdminLoading } from '../../AdminPages';
export default async function AdminUserPage({ params }: { params: Promise<{ id: string }> }) { const { id } = await params; return <Suspense fallback={<AdminLoading />}><AdminDataPage section="user" userId={id} /></Suspense>; }
