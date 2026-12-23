import { Suspense } from 'react';
import AdminDataPage, { AdminLoading } from '../AdminPages';
export default function AdminProjects() { return <Suspense fallback={<AdminLoading />}><AdminDataPage section="projects" /></Suspense>; }
