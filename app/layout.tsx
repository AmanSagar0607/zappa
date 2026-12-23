import { ClerkProvider } from '@clerk/nextjs';
import type { Metadata, Viewport } from 'next';
import { Geist, Geist_Mono } from 'next/font/google';
import './globals.css';
import ThemeProvider from './theme-provider';
import { Toaster } from '@/components/ui/sonner';
import { clerkConfigured } from '@/lib/clerk-config';
import { Analytics } from '@aman-sagar06077/zappa-analytics/next';
import AuthDataCache from './auth-data-cache';
import LoadingProbe from './loading-probe';

const geistSans = Geist({ subsets: ['latin'], variable: '--font-geist-sans' });
const geistMono = Geist_Mono({ subsets: ['latin'], variable: '--font-geist-mono' });

export const metadata: Metadata = {
  title: 'Zappa — Calm analytics for independent developers',
  description:
    'A quiet analytics workspace for independent developers. Create an account, connect a site, and see what people actually do — nothing more.',
};

export const viewport: Viewport = { themeColor: '#F0EFEB' };

const clerkAppearance = {
  variables: {
    colorPrimary: '#c12c10',
    colorBackground: 'var(--popover)',
    colorInputBackground: 'var(--popover)',
    colorInputText: 'var(--foreground)',
    colorText: 'var(--foreground)',
    colorTextSecondary: 'var(--muted-foreground)',
    colorNeutral: 'var(--foreground)',
    borderRadius: '0.75rem',
  },
  elements: {
    cardBox: 'shadow-none',
    card: 'shadow-none border border-border',
    formButtonPrimary: 'font-semibold shadow-none hover:opacity-90',
    footerActionLink: 'underline-offset-4 hover:underline',
    formFieldInput: 'focus:ring-2 focus:ring-offset-0',
  },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const app = <ThemeProvider>{children}<Toaster /></ThemeProvider>;

  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable}`} suppressHydrationWarning>
      <head>
        <script id="Zappa-theme-init" dangerouslySetInnerHTML={{ __html: `
          (() => {
            const root = document.documentElement;
            let theme = 'light';
            try {
              const saved = localStorage.getItem('Zappa-theme');
              if (saved === 'dark' || saved === 'light' || saved === 'system') theme = saved;
            } catch {}
            const resolved = theme === 'system'
              ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')
              : theme;
            root.classList.remove('light', 'dark');
            root.classList.add('js', resolved);
            root.dataset.theme = resolved;
            root.style.colorScheme = resolved;
          })();
        ` }} />
      </head>
      <body>
        {process.env.NODE_ENV === 'development' && <LoadingProbe />}
        {clerkConfigured ? <ClerkProvider appearance={clerkAppearance}><AuthDataCache>{app}</AuthDataCache></ClerkProvider> : app}
        <Analytics
          projectId={process.env.NEXT_PUBLIC_ZAPPA_PROJECT_ID!}
          writeKey={process.env.NEXT_PUBLIC_ZAPPA_WRITE_KEY!}
          endpoint={process.env.NEXT_PUBLIC_ZAPPA_ENDPOINT}
        />
      </body>
    </html>
  );
}
