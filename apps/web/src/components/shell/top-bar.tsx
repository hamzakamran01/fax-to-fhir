'use client';

import { Search } from 'lucide-react';
import { usePathname } from 'next/navigation';
import { Breadcrumbs } from '@/components/ui/breadcrumbs';
import { Kbd } from '@/components/ui/kbd';
import { crumbsFor } from '@/lib/ui/nav';
import { openCommandPalette } from './command-palette';

/** Breadcrumbs on the left, search (the command palette) on the right. */
export function TopBar({ documentLabel }: { documentLabel?: string | undefined }) {
  const pathname = usePathname();
  return (
    <div className="bg-surface/80 border-border sticky top-0 z-(--z-sticky) flex h-12 shrink-0 items-center gap-4 border-b px-4 backdrop-blur-sm lg:px-6">
      <Breadcrumbs crumbs={crumbsFor(pathname, documentLabel)} className="flex-1" />
      <button
        type="button"
        onClick={openCommandPalette}
        className="border-border bg-surface-muted text-muted-foreground hover:text-foreground hover:border-border-strong flex h-8 w-56 items-center gap-2 rounded-md border px-2.5 text-[13px] transition-colors max-sm:w-8 max-sm:justify-center max-sm:px-0"
      >
        <Search className="size-4 shrink-0" aria-hidden />
        <span className="flex-1 text-left max-sm:sr-only">Search or jump to</span>
        <span className="flex gap-0.5 max-sm:hidden" aria-hidden>
          <Kbd>Ctrl</Kbd>
          <Kbd>K</Kbd>
        </span>
      </button>
    </div>
  );
}
