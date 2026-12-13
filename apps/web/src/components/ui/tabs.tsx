'use client';

import { Tabs as T } from 'radix-ui';
import type { ComponentProps } from 'react';
import { cn } from '@/lib/utils';

export const Tabs = T.Root;
export const TabsContent = T.Content;

export function TabsList({ className, ...props }: ComponentProps<typeof T.List>) {
  return (
    <T.List
      className={cn(
        // Scrolls sideways instead of wrapping or clipping when a panel gets more tabs.
        'border-border flex items-center gap-1 overflow-x-auto border-b px-3 [scrollbar-width:none]',
        className,
      )}
      {...props}
    />
  );
}

export function TabsTrigger({ className, ...props }: ComponentProps<typeof T.Trigger>) {
  return (
    <T.Trigger
      className={cn(
        'text-muted-foreground hover:text-foreground data-[state=active]:text-foreground data-[state=active]:after:bg-primary relative inline-flex h-10 shrink-0 items-center gap-1.5 px-2.5 text-sm whitespace-nowrap font-medium transition-colors after:absolute after:inset-x-1 after:-bottom-px after:h-0.5 after:rounded-full [&_svg]:size-4',
        className,
      )}
      {...props}
    />
  );
}
