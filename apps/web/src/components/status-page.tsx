import type { ReactNode } from 'react';
import { LogoMark } from '@/components/brand/logo';
import { SyntheticDataBanner } from '@/components/synthetic-data-banner';

/** Full-page message outside the app shell: not found, errors, missing role. */
export function StatusPage({
  code,
  title,
  children,
  actions,
}: {
  code?: string;
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="flex min-h-dvh flex-col">
      <SyntheticDataBanner />
      <main
        id="main"
        className="mx-auto flex w-full max-w-md flex-1 flex-col items-center justify-center gap-4 px-6 py-16 text-center"
      >
        <LogoMark size={40} />
        {code ? (
          <p className="text-primary font-mono text-xs font-semibold tracking-widest">{code}</p>
        ) : null}
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {children ? <div className="text-muted-foreground text-sm">{children}</div> : null}
        {actions ? <div className="mt-2 flex flex-wrap justify-center gap-2">{actions}</div> : null}
      </main>
    </div>
  );
}
