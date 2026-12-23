import { Suspense } from 'react';
import AdminDataPage, { AdminLoading } from '../AdminPages';
export default function AdminSystem() { return <Suspense fallback={<AdminLoading />}><AdminDataPage section="system" /></Suspense>; }
