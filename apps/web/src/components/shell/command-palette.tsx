'use client';

import {
  Activity,
  AlarmClock,
  ChartColumn,
  CornerDownLeft,
  FileSearch,
  FileStack,
  Monitor,
  Moon,
  Rows2,
  Rows4,
  Search,
  Sun,
  TriangleAlert,
  UserCheck,
} from 'lucide-react';
import { Dialog as D } from 'radix-ui';
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useId, useMemo, useState, type ReactNode } from 'react';
import { Kbd } from '@/components/ui/kbd';
import { documentIdFrom, rank, sectionsFor } from '@/lib/ui/nav';
import { applyPreference } from '@/lib/ui/theme';
import { cn } from '@/lib/utils';

interface Command {
  id: string;
  group: 'Go to' | 'Queue' | 'Document' | 'Preferences';
  label: string;
  description?: string;
  keywords?: readonly string[];
  icon: ReactNode;
  run: () => void;
}

const SECTION_ICONS: Record<string, ReactNode> = {
  '/queue': <FileStack />,
  '/operations': <Activity />,
  '/dashboard': <ChartColumn />,
};

/** Opens with Ctrl+K or Cmd+K anywhere in the signed-in app. */
export function CommandPalette({ permissions }: { permissions: readonly string[] }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const listId = useId();

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setOpen((o) => !o);
      }
    }
    function onOpen() {
      setOpen(true);
    }
    window.addEventListener('keydown', onKey);
    window.addEventListener('faxfhir:command-palette', onOpen);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('faxfhir:command-palette', onOpen);
    };
  }, []);

  const go = useCallback(
    (href: string) => {
      setOpen(false);
      router.push(href);
    },
    [router],
  );

  const commands = useMemo<Command[]>(() => {
    const list: Command[] = sectionsFor(permissions).map((s) => ({
      id: `go:${s.href}`,
      group: 'Go to',
      label: s.label,
      description: s.description,
      keywords: s.keywords,
      icon: SECTION_ICONS[s.href] ?? <FileStack />,
      run: () => go(s.href),
    }));
    if (permissions.includes('queue:view')) {
      list.push(
        {
          id: 'queue:overdue',
          group: 'Queue',
          label: 'Overdue referrals',
          keywords: ['sla', 'late', 'breach'],
          icon: <AlarmClock />,
          run: () => go('/queue?sla=overdue'),
        },
        {
          id: 'queue:attention',
          group: 'Queue',
          label: 'Needs attention',
          keywords: ['flagged', 'problems', 'low confidence'],
          icon: <TriangleAlert />,
          run: () => go('/queue?state=NEEDS_ATTENTION'),
        },
        {
          id: 'queue:mine',
          group: 'Queue',
          label: 'Assigned to me',
          keywords: ['my work', 'claimed'],
          icon: <UserCheck />,
          run: () => go('/queue?assigned=me'),
        },
      );
    }
    const prefs: Array<[string, string, string, ReactNode]> = [
      ['theme', 'system', 'Theme: match the system', <Monitor key="m" />],
      ['theme', 'light', 'Theme: light', <Sun key="s" />],
      ['theme', 'dark', 'Theme: dark', <Moon key="d" />],
      ['density', 'comfortable', 'Density: comfortable', <Rows2 key="c" />],
      ['density', 'compact', 'Density: compact', <Rows4 key="p" />],
    ];
    for (const [kind, value, label, icon] of prefs) {
      list.push({
        id: `pref:${kind}:${value}`,
        group: 'Preferences',
        label,
        keywords: [kind, 'appearance', 'display'],
        icon,
        run: () => {
          applyPreference(kind as 'theme' | 'density', value);
          setOpen(false);
        },
      });
    }
    return list;
  }, [permissions, go]);

  const results = useMemo(() => {
    const id = documentIdFrom(query);
    const ranked = rank(commands, query);
    if (id && permissions.includes('document:review')) {
      return [
        {
          id: `doc:${id}`,
          group: 'Document' as const,
          label: `Open document ${id.slice(0, 8)}`,
          description: 'Jump straight to the review workspace',
          icon: <FileSearch />,
          run: () => go(`/documents/${id}`),
        },
        ...ranked,
      ];
    }
    return ranked;
  }, [commands, query, permissions, go]);

  const clamped = Math.min(active, Math.max(0, results.length - 1));

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setActive((clamped + 1) % Math.max(1, results.length));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActive((clamped - 1 + results.length) % Math.max(1, results.length));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      results[clamped]?.run();
    }
  }

  return (
    <D.Root
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) {
          setQuery('');
          setActive(0);
        }
      }}
    >
      <D.Portal>
        <D.Overlay className="animate-fade-in fixed inset-0 z-50 bg-black/40 backdrop-blur-[2px]" />
        <D.Content
          aria-describedby={undefined}
          className="bg-surface border-border animate-slide-up fixed top-[12vh] left-1/2 z-50 flex max-h-[70vh] w-[calc(100vw-2rem)] max-w-xl -translate-x-1/2 flex-col overflow-hidden rounded-xl border shadow-lg"
        >
          <D.Title className="sr-only">Command palette</D.Title>
          <div className="border-border flex items-center gap-2.5 border-b px-4">
            <Search className="text-muted-foreground size-4 shrink-0" aria-hidden />
            <input
              autoFocus
              role="combobox"
              aria-expanded
              aria-controls={listId}
              aria-activedescendant={results[clamped] ? `${listId}-${clamped}` : undefined}
              aria-autocomplete="list"
              aria-label="Search commands, or paste a document id"
              placeholder="Search commands, or paste a document id"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setActive(0);
              }}
              onKeyDown={onKeyDown}
              className="placeholder:text-subtle-foreground h-12 min-w-0 flex-1 bg-transparent text-sm outline-none"
            />
            <Kbd>Esc</Kbd>
          </div>
          <ul id={listId} role="listbox" aria-label="Commands" className="overflow-y-auto p-2">
            {results.length === 0 ? (
              <li className="text-muted-foreground px-3 py-8 text-center text-sm">
                Nothing matches. Try a section name, or paste a full document id.
              </li>
            ) : null}
            {results.map((command, index) => {
              const header =
                index === 0 || results[index - 1]?.group !== command.group ? command.group : null;
              const selected = index === clamped;
              return (
                <li key={command.id} role="presentation">
                  {header ? (
                    <p
                      role="presentation"
                      className="text-subtle-foreground px-2.5 pt-2 pb-1 text-[11px] font-semibold tracking-wider uppercase"
                    >
                      {header}
                    </p>
                  ) : null}
                  <div
                    id={`${listId}-${index}`}
                    role="option"
                    aria-selected={selected}
                    onMouseMove={() => setActive(index)}
                    onClick={() => command.run()}
                    className={cn(
                      'flex cursor-pointer items-center gap-3 rounded-md px-2.5 py-2 text-sm [&_svg]:size-4 [&_svg]:shrink-0',
                      selected
                        ? 'bg-primary-subtle text-primary-subtle-foreground'
                        : 'text-foreground',
                    )}
                  >
                    <span className={selected ? '' : 'text-muted-foreground'}>{command.icon}</span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium">{command.label}</span>
                      {command.description ? (
                        <span className="text-muted-foreground block truncate text-xs">
                          {command.description}
                        </span>
                      ) : null}
                    </span>
                    {selected ? <CornerDownLeft className="opacity-70" aria-hidden /> : null}
                  </div>
                </li>
              );
            })}
          </ul>
          <div className="border-border text-subtle-foreground bg-surface-muted/60 flex items-center gap-3 border-t px-4 py-2 text-[11px]">
            <span>
              <Kbd>↑</Kbd> <Kbd>↓</Kbd> to move
            </span>
            <span>
              <Kbd>Enter</Kbd> to run
            </span>
            <span className="ml-auto">
              <Kbd>Ctrl</Kbd> <Kbd>K</Kbd> anywhere
            </span>
          </div>
        </D.Content>
      </D.Portal>
    </D.Root>
  );
}

/** Opens the palette from a button (for pointer users and touch). */
export function openCommandPalette(): void {
  window.dispatchEvent(new Event('faxfhir:command-palette'));
}
