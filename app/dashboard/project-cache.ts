import type { ScopedMutator } from 'swr';
import type { Project } from './DashboardView';

type ProjectChange =
  | ['create', string, Project]
  | ['rename', string, Pick<Project, 'name'>]
  | ['delete', string, Record<string, never>]
  | ['verify', string, { verified: boolean }];

export async function updateProjectCache(mutate: ScopedMutator, ...[action, id, payload]: ProjectChange) {
  const projectPath = `/api/projects/${encodeURIComponent(id)}`;
  const options = { revalidate: false };
  await Promise.all([
    mutate<Project[]>('/api/projects', current => {
      const projects = current ?? [];
      if (action === 'create') {
        const { write_key: _writeKey, ...project } = payload;
        return [...projects.filter(item => item.id !== id), project];
      }
      if (action === 'delete') return projects.filter(item => item.id !== id);
      return projects.map(item => item.id === id ? { ...item, ...payload } : item);
    }, options),
    mutate(key => typeof key === 'string' && (
      key === projectPath || key.startsWith(projectPath + '/') || key.startsWith(projectPath + '?')
    ), undefined, options),
  ]);
}
