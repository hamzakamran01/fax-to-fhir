import { Activity, FileStack, FileText, Inbox, Send, ShieldCheck } from 'lucide-react';
import type { Metadata } from 'next';
import { cookies } from 'next/headers';
import type { ReactNode } from 'react';
import { Logo, LogoMark } from '@/components/brand/logo';
import { PriorityBadge, SlaBadge, StateBadge } from '@/components/status';
import { SyntheticDataBanner } from '@/components/synthetic-data-banner';
import { Avatar } from '@/components/ui/avatar';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Callout } from '@/components/ui/callout';
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { DescriptionList } from '@/components/ui/description-list';
import { EmptyState } from '@/components/ui/empty-state';
import { Input, Label, Textarea } from '@/components/ui/input';
import { Kbd } from '@/components/ui/kbd';
import { ConfidenceMeter } from '@/components/ui/meter';
import { Progress } from '@/components/ui/progress';
import { SectionHeader } from '@/components/ui/section-header';
import { Separator } from '@/components/ui/separator';
import { Skeleton } from '@/components/ui/skeleton';
import { Spinner } from '@/components/ui/spinner';
import { Stat } from '@/components/ui/stat';
import { DENSITY_COOKIE, parseDensity, parseTheme, THEME_COOKIE } from '@/lib/ui/theme';
import { DesignControls } from './design-controls';

export const metadata: Metadata = { title: 'Design system' };

const SURFACES = [
  ['background', 'Page'],
  ['surface', 'Surface'],
  ['surface-muted', 'Muted'],
  ['surface-sunken', 'Sunken'],
  ['nav', 'Rail'],
] as const;

const TONES = [
  ['primary', 'Primary', 'Actions, focus, the selected row'],
  ['info', 'Info', 'Neutral notices'],
  ['success', 'Success', 'Written, ready, confirmed'],
  ['warning', 'Warning', 'Needs attention, due soon'],
  ['danger', 'Danger', 'Failed, overdue, destructive'],
] as const;

const CHART = ['chart-1', 'chart-2', 'chart-3', 'chart-4', 'chart-5'] as const;

function Section({
  id,
  title,
  description,
  children,
}: {
  id: string;
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="scroll-mt-20 space-y-4">
      <SectionHeader id={id} as="h2" size="lg" title={title} description={description} />
      {children}
    </section>
  );
}

function Swatch({ token, label, note }: { token: string; label: string; note?: string }) {
  return (
    <div className="flex items-center gap-3">
      <span
        aria-hidden
        className="border-border size-10 shrink-0 rounded-md border shadow-sm"
        style={{ background: `var(--${token})` }}
      />
      <span className="min-w-0">
        <span className="block text-[13px] font-medium">{label}</span>
        <span className="text-muted-foreground block font-mono text-[11px]">--{token}</span>
        {note ? <span className="text-muted-foreground block text-xs">{note}</span> : null}
      </span>
    </div>
  );
}

const NAV = [
  ['foundations', 'Foundations'],
  ['actions', 'Actions'],
  ['status', 'Status'],
  ['feedback', 'Feedback'],
  ['forms', 'Forms'],
  ['data', 'Data display'],
  ['layout', 'Layout'],
] as const;

/**
 * Living reference for the review app's design system. Static, public and
 * free of data: every example value below is invented.
 */
export default async function DesignSystemPage() {
  const jar = await cookies();
  return (
    <div className="min-h-dvh">
      <SyntheticDataBanner />
      <header className="bg-surface/85 border-border sticky top-0 z-(--z-sticky) border-b backdrop-blur-sm">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-4 px-6 py-3">
          <Logo subtitle="Design system" />
          <nav aria-label="Sections" className="ml-auto hidden gap-1 md:flex">
            {NAV.map(([id, label]) => (
              <a
                key={id}
                href={`#${id}`}
                className="text-muted-foreground hover:text-foreground hover:bg-surface-muted rounded-md px-2.5 py-1.5 text-[13px] font-medium transition-colors"
              >
                {label}
              </a>
            ))}
          </nav>
          <DesignControls
            initialTheme={parseTheme(jar.get(THEME_COOKIE)?.value)}
            initialDensity={parseDensity(jar.get(DENSITY_COOKIE)?.value)}
          />
        </div>
      </header>

      <main id="main" className="mx-auto max-w-6xl space-y-14 px-6 py-10">
        <div className="max-w-3xl space-y-3">
          <Badge tone="primary" dot>
            Version 2
          </Badge>
          <h1 className="text-3xl font-semibold tracking-tight">FaxToFHIR design system</h1>
          <p className="text-muted-foreground text-base leading-relaxed">
            The components and tokens behind the review app. They are built for long review
            sessions: calm surfaces, dense but readable data, and status that never relies on color
            alone. Every pair of text and background colors meets WCAG 2.1 AA contrast in both
            themes.
          </p>
          <p className="text-muted-foreground text-sm">
            Try the theme and density switches above; everything on this page follows them.
          </p>
        </div>

        <Section
          id="foundations"
          title="Foundations"
          description="Semantic tokens in OKLCH. Components never use raw palette colors, so a theme is a token swap."
        >
          <div className="grid gap-6 lg:grid-cols-3">
            <Card>
              <CardHeader>
                <CardTitle>Surfaces</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                {SURFACES.map(([token, label]) => (
                  <Swatch key={token} token={token} label={label} />
                ))}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Tones</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                {TONES.map(([token, label, note]) => (
                  <Swatch key={token} token={token} label={label} note={note} />
                ))}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Charts</CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="flex gap-1.5">
                  {CHART.map((token) => (
                    <span
                      key={token}
                      className="h-16 flex-1 rounded-md"
                      style={{ background: `var(--${token})` }}
                      title={`--${token}`}
                    />
                  ))}
                </div>
                <p className="text-muted-foreground text-xs">
                  Ordered categorical palette; series keep their color across charts. Values are
                  always also given in a table or label.
                </p>
                <Separator />
                <div className="space-y-1">
                  <p className="text-3xl font-semibold tracking-tight">Display 30</p>
                  <p className="text-xl font-semibold tracking-tight">Title 20</p>
                  <p className="text-sm">Body 14, the default for data</p>
                  <p className="text-muted-foreground text-xs">Caption 12</p>
                  <p className="font-mono text-xs tabular-nums">Mono 1234567893</p>
                </div>
              </CardContent>
            </Card>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <Card className="p-4">
              <p className="text-sm font-medium">Motion</p>
              <p className="text-muted-foreground mt-1 text-xs">
                120, 180 and 280 ms with a standard and an emphasized curve. Reduced motion removes
                it.
              </p>
            </Card>
            <Card className="p-4">
              <p className="text-sm font-medium">Density</p>
              <p className="text-muted-foreground mt-1 text-xs">
                Comfortable or compact, one attribute on the root: tables and controls read it.
              </p>
            </Card>
            <Card className="p-4">
              <p className="text-sm font-medium">Brand</p>
              <div className="mt-2 flex items-center gap-3">
                <LogoMark />
                <LogoMark size={24} />
                <span className="text-muted-foreground text-xs">
                  A fax page resolving into a record
                </span>
              </div>
            </Card>
          </div>
        </Section>

        <Section
          id="actions"
          title="Actions"
          description="One primary action per view. Destructive actions are red and always confirm."
        >
          <Card>
            <CardContent className="space-y-4">
              <div className="flex flex-wrap items-center gap-2">
                <Button variant="primary">
                  <Send aria-hidden /> Approve and write
                </Button>
                <Button>Outline</Button>
                <Button variant="secondary">Secondary</Button>
                <Button variant="subtle">Subtle</Button>
                <Button variant="ghost">Ghost</Button>
                <Button variant="danger">Reject</Button>
                <Button variant="danger-outline">Discard draft</Button>
                <Button variant="link">Link</Button>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button size="xs">Extra small</Button>
                <Button size="sm">Small</Button>
                <Button>Medium</Button>
                <Button size="lg">Large</Button>
                <Button variant="primary" loading>
                  Saving
                </Button>
                <Button disabled>Disabled</Button>
              </div>
              <p className="text-muted-foreground flex flex-wrap items-center gap-1.5 text-xs">
                Keyboard first: <Kbd>j</Kbd> <Kbd>k</Kbd> move, <Kbd>a</Kbd> approve,{' '}
                <Kbd>Ctrl</Kbd> <Kbd>K</Kbd> search, <Kbd>?</Kbd> all shortcuts.
              </p>
            </CardContent>
          </Card>
        </Section>

        <Section
          id="status"
          title="Status"
          description="Every status pairs a color with an icon and a word."
        >
          <Card>
            <CardContent className="space-y-4">
              <div className="flex flex-wrap gap-2">
                {[
                  'NEEDS_ATTENTION',
                  'READY_FOR_REVIEW',
                  'APPROVED',
                  'WRITING',
                  'WRITTEN',
                  'WRITE_FAILED',
                  'REJECTED',
                ].map((state) => (
                  <StateBadge key={state} state={state} />
                ))}
              </div>
              <div className="flex flex-wrap gap-2">
                <PriorityBadge priority="stat" />
                <PriorityBadge priority="urgent" />
                <PriorityBadge priority="routine" />
                <SlaBadge status="overdue" label="12 min over" />
                <SlaBadge status="due_soon" label="Due in 40 min" />
                <SlaBadge status="on_track" label="Due in 3 h" />
              </div>
              <div className="flex flex-wrap gap-2">
                {(['neutral', 'primary', 'info', 'success', 'warning', 'danger'] as const).map(
                  (tone) => (
                    <Badge key={tone} tone={tone} dot>
                      {tone}
                    </Badge>
                  ),
                )}
              </div>
              <div className="flex flex-wrap items-center gap-4">
                <ConfidenceMeter value={0.97} />
                <ConfidenceMeter value={0.81} />
                <ConfidenceMeter value={0.52} />
              </div>
            </CardContent>
          </Card>
        </Section>

        <Section
          id="feedback"
          title="Feedback"
          description="Callouts explain the surrounding content; danger is announced to screen readers."
        >
          <div className="grid gap-3 md:grid-cols-2">
            <Callout tone="info" title="Nothing is written until you approve">
              Model output never reaches the EHR on its own.
            </Callout>
            <Callout tone="success" title="Written to the EHR">
              Patient, ServiceRequest and Provenance were created.
            </Callout>
            <Callout
              tone="warning"
              title="Check delivery"
              action={<Button size="xs">It was delivered</Button>}
            >
              The send may or may not have reached the patient.
            </Callout>
            <Callout tone="danger" title="The write failed">
              The EHR refused the bundle. Retrying is safe.
            </Callout>
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            <Card>
              <EmptyState icon={<Inbox />} title="The queue is clear">
                New referrals appear here as soon as they are processed.
              </EmptyState>
            </Card>
            <Card className="space-y-3 p-4">
              <p className="flex items-center gap-2 text-sm">
                <Spinner /> Reading payer determinations
              </p>
              <Skeleton className="h-4 w-3/4" />
              <Skeleton className="h-4 w-1/2" />
              <Skeleton className="h-16" />
            </Card>
            <Card className="space-y-4 p-4">
              <div className="space-y-1.5">
                <p className="text-xs font-medium">Checklist items on file</p>
                <Progress value={5} max={7} label="Checklist items on file" tone="warning" />
              </div>
              <div className="space-y-1.5">
                <p className="text-xs font-medium">Pages read</p>
                <Progress value={12} max={12} label="Pages read" tone="success" />
              </div>
            </Card>
          </div>
        </Section>

        <Section
          id="forms"
          title="Forms"
          description="Labels are always visible; hints and errors are tied to the control."
        >
          <Card>
            <CardContent className="grid gap-4 md:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="ds-name">Given name</Label>
                <Input id="ds-name" defaultValue="Aurelia" />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="ds-npi">Referring NPI</Label>
                <Input
                  id="ds-npi"
                  defaultValue="123456789"
                  aria-invalid
                  aria-describedby="ds-npi-e"
                />
                <p id="ds-npi-e" className="text-danger-foreground text-xs font-medium">
                  An NPI has 10 digits.
                </p>
              </div>
              <div className="space-y-1.5 md:col-span-2">
                <Label htmlFor="ds-reason">Rejection reason</Label>
                <Textarea id="ds-reason" rows={3} placeholder="Shown in the audit log" />
              </div>
            </CardContent>
            <CardFooter>
              <Button>Cancel</Button>
              <Button variant="primary">Save</Button>
            </CardFooter>
          </Card>
        </Section>

        <Section
          id="data"
          title="Data display"
          description="Numbers use tabular figures; deltas know whether up is good."
        >
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Received today" value={48} delta={12} icon={<FileStack />} />
            <Stat
              label="Median time to approve"
              value="6.4"
              unit="min"
              delta={-18}
              goodWhen="down"
            />
            <Stat label="Failed writes" value={0} hint="Last 7 days" icon={<Activity />} />
            <Stat
              label="Cost per document"
              value="$0.031"
              delta={4}
              goodWhen="down"
              icon={<ShieldCheck />}
            />
          </div>
          <Card>
            <CardHeader>
              <CardTitle>Payer determination</CardTitle>
              <Badge tone="danger" dot>
                Denied
              </Badge>
            </CardHeader>
            <CardContent>
              <DescriptionList
                items={[
                  { term: 'Reference number', value: 'PA-2026-004471', meta: '96%' },
                  { term: 'Member', value: 'Aurelia Quillfeather', meta: '91%' },
                  { term: 'Member ID', value: 'XQZ123456789', meta: '88%' },
                  { term: 'Service', value: null },
                ]}
              />
            </CardContent>
          </Card>
        </Section>

        <Section
          id="layout"
          title="Layout"
          description="Cards group related content; section headers name it and hold its action."
        >
          <Card>
            <CardHeader>
              <div>
                <CardTitle>Requests for this referral</CardTitle>
                <CardDescription>Approved letters to the referring office</CardDescription>
              </div>
              <Button size="sm">New request</Button>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex items-center gap-3">
                <Avatar name="Dana Demo" />
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium">REQ-7F3A2C</p>
                  <p className="text-muted-foreground text-xs">Approved 5 min ago by you</p>
                </div>
                <Badge tone="success" dot>
                  Faxed
                </Badge>
              </div>
              <Separator />
              <div className="flex items-center gap-3">
                <Avatar name="Sam Demo" />
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium">REQ-19BD04</p>
                  <p className="text-muted-foreground text-xs">Approved 2 h ago by Sam</p>
                </div>
                <Badge tone="warning" dot>
                  Not faxed yet
                </Badge>
              </div>
            </CardContent>
            <CardFooter className="justify-start">
              <FileText className="text-muted-foreground size-4" aria-hidden />
              <span className="text-muted-foreground text-xs">
                Letters are printed and faxed by staff; the system never sends them.
              </span>
            </CardFooter>
          </Card>
        </Section>
      </main>
    </div>
  );
}
