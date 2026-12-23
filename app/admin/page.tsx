import { Suspense } from 'react';
import AdminDataPage, { AdminLoading } from './AdminPages';
export default function AdminOverview() { return <Suspense fallback={<AdminLoading />}><AdminDataPage section="overview" /></Suspense>; }
