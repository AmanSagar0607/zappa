import 'server-only';

export type BusinessInfo = { brand_name: string; legal_operator: string; postal_address: string; privacy_email: string; support_email: string };
const defaults: BusinessInfo = { brand_name: 'Zappa', legal_operator: 'Aman Sagar', postal_address: '', privacy_email: 'hello@zappa.in', support_email: 'support@zappa.in' };

export async function getBusinessInfo(): Promise<BusinessInfo> {
  if (!process.env.BACKEND_URL) return { ...defaults };
  try {
    const response = await fetch(new URL('/api/business-info', process.env.BACKEND_URL), { cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(8000) });
    if (!response.ok) return { ...defaults };
    const data = await response.json();
    const info = { ...defaults };
    for (const key of Object.keys(defaults) as (keyof BusinessInfo)[]) {
      const value = data?.[key];
      if (typeof value === 'string' && value.length <= (key === 'postal_address' ? 1000 : 254) && (key === 'postal_address' || value.trim())) info[key] = value;
    }
    for (const key of ['privacy_email', 'support_email'] as const) if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(info[key])) info[key] = defaults[key];
    return info;
  } catch { return { ...defaults }; }
}
