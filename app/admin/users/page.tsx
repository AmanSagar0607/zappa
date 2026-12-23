import { Suspense } from 'react';
import AdminDataPage, { AdminLoading } from '../AdminPages';
export default function AdminUsers() { return <Suspense fallback={<AdminLoading />}><AdminDataPage section="users" /></Suspense>; }
