import { Activity, ChartColumn, FileStack, ShieldCheck } from 'lucide-react';
import { cookies } from 'next/headers';
import type { ReactNode } from 'react';
import { SyntheticDataBanner } from '@/components/synthetic-data-banner';
import { apiGet, type Me } from '@/lib/auth/server';
import type { Session } from '@/lib/auth/session';
import type { QueuePage } from '@/lib/queue/types';
import { DENSITY_COOKIE, parseDensity, parseTheme, THEME_COOKIE } from '@/lib/ui/theme';
import { sectionsFor } from '@/lib/ui/nav';
import { cn } from '@/lib/utils';
import { CommandPalette } from './command-palette';
import { NavLink } from './nav-link';
import { TopBar } from './top-bar';
import { UserMenu } from './user-menu';

const NAV_ICONS: Record<string, ReactNode> = {
  '/queue': <FileStack />,
  '/operations': <Activity />,
  '/dashboard': <ChartColumn />,
};

export const ROLE_LABELS: Record<Me['role'], string> = {
  coordinator: 'Intake coordinator',
  supervisor: 'Supervisor',
  admin: 'Administrator',
};

export interface WritesSummary {
  paused: boolean;
  counts: Record<string, number>;
}

/**
 * Signed-in frame: navigation rail, synthetic-data notice, and the page.
 * The rail shows live workload (queue size, failed writes) and the write switch state.
 */
export async function AppShell({
  session,
  me,
  children,
  fullHeight = false,
  documentLabel,
}: {
  session: Session;
  me: Me;
  children: ReactNode;
  /** Last breadcrumb on a document page. */
  documentLabel?: string;
  /** Pages that manage their own scrolling (the review workspace). */
  fullHeight?: boolean;
}) {
  const can = (p: string) => me.permissions.includes(p);
  const [queue, writes] = await Promise.all([
    can('queue:view')
      ? apiGet<QueuePage>(session, '/v1/queue?limit=1').catch(() => null)
      : Promise.resolve(null),
    can('queue:view')
      ? apiGet<WritesSummary>(session, '/v1/writes').catch(() => null)
      : Promise.resolve(null),
  ]);
  const jar = await cookies();
  const theme = parseTheme(jar.get(THEME_COOKIE)?.value);
  const density = parseDensity(jar.get(DENSITY_COOKIE)?.value);
  const waiting = queue ? queue.counts.NEEDS_ATTENTION + queue.counts.READY_FOR_REVIEW : undefined;
  const name = session.displayName || me.practitioner.replace(/^Practitioner\//, '');

  return (
    <div className="flex h-dvh overflow-hidden">
      <a
        href="#main"
        className="bg-primary text-primary-foreground sr-only z-50 rounded-md px-3 py-2 text-sm focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <aside
        aria-label="Main navigation"
        className="bg-nav border-nav-border flex w-16 shrink-0 flex-col border-r lg:w-60"
      >
        <div className="flex h-14 items-center gap-2.5 px-4">
          <span className="bg-primary text-primary-foreground flex size-8 shrink-0 items-center justify-center rounded-lg">
            <FileStack className="size-[18px]" aria-hidden />
          </span>
          <span className="hidden lg:block">
            <span className="text-nav-foreground block text-sm leading-tight font-semibold tracking-tight">
              FaxToFHIR
            </span>
            <span className="text-nav-muted block text-[11px] leading-tight">Referral intake</span>
          </span>
        </div>
        <nav aria-label="Sections" className="flex flex-1 flex-col gap-1 px-3 pt-3">
          <p className="text-nav-muted hidden px-2.5 pb-1 text-[11px] font-semibold tracking-wider uppercase lg:block">
            Workspace
          </p>
          {sectionsFor(me.permissions).map((section) => (
            <NavLink
              key={section.href}
              href={section.href}
              icon={NAV_ICONS[section.href]}
              label={section.label}
              count={
                section.href === '/queue'
                  ? waiting
                  : section.href === '/operations'
                    ? writes?.counts.failed
                    : undefined
              }
              countTone={section.href === '/operations' ? 'danger' : 'neutral'}
            />
          ))}
        </nav>
        {writes ? (
          <div className="px-3 pb-2">
            <a
              href="/operations"
              className={cn(
                'flex items-center gap-2 rounded-md border px-2.5 py-2 text-xs font-medium',
                writes.paused
                  ? 'border-danger/60 bg-danger/15 text-nav-foreground'
                  : 'border-nav-border text-nav-muted hover:text-nav-foreground',
              )}
            >
              <span
                aria-hidden
                className={cn(
                  'size-2 shrink-0 rounded-full',
                  writes.paused ? 'bg-danger animate-pulse' : 'bg-success',
                )}
              />
              <span className="hidden lg:inline">
                EHR writes {writes.paused ? 'paused' : 'running'}
              </span>
              <span className="sr-only lg:hidden">
                EHR writes {writes.paused ? 'paused' : 'running'}
              </span>
            </a>
          </div>
        ) : null}
        <div className="border-nav-border border-t p-3">
          <UserMenu name={name} role={ROLE_LABELS[me.role]} theme={theme} density={density} />
        </div>
        <p className="text-nav-muted hidden items-center gap-1.5 px-4 pb-3 text-[11px] lg:flex">
          <ShieldCheck className="size-3.5" aria-hidden /> HIPAA-aware design, synthetic data
        </p>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <SyntheticDataBanner />
        <TopBar documentLabel={documentLabel} />
        <main
          id="main"
          tabIndex={-1}
          className={cn(
            'min-h-0 flex-1 outline-none',
            fullHeight ? 'overflow-hidden' : 'overflow-y-auto',
          )}
        >
          {children}
        </main>
      </div>
      <CommandPalette permissions={me.permissions} />
    </div>
  );
}

/** Page header used inside the shell: title, supporting line, actions. */
export function PageHeader({
  title,
  description,
  actions,
  eyebrow,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  eyebrow?: ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {eyebrow ? (
          <div className="text-muted-foreground mb-1 text-xs font-medium">{eyebrow}</div>
        ) : null}
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {description ? <p className="text-muted-foreground mt-1 text-sm">{description}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}
