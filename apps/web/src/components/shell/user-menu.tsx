'use client';

import { ChevronsUpDown, LogOut, Monitor, Moon, Rows2, Rows4, Sun } from 'lucide-react';
import { useRef, useState } from 'react';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { initials } from '@/lib/ui/format';
import { applyPreference, type Density, type ThemePreference } from '@/lib/ui/theme';

export function UserMenu({
  name,
  role,
  theme,
  density,
}: {
  name: string;
  role: string;
  theme: ThemePreference;
  density: Density;
}) {
  const [current, setCurrent] = useState(theme);
  const [rows, setRows] = useState(density);
  const signOut = useRef<HTMLFormElement>(null);

  function choose(value: string) {
    setCurrent(value as ThemePreference);
    applyPreference('theme', value);
  }

  function chooseDensity(value: string) {
    setRows(value as Density);
    applyPreference('density', value);
  }

  return (
    <>
      <form ref={signOut} action="/auth/logout" method="post" className="hidden" />
      <DropdownMenu>
        <DropdownMenuTrigger className="hover:bg-nav-active text-nav-foreground flex w-full items-center gap-2.5 rounded-md p-2 text-left transition-colors">
          <span
            aria-hidden
            className="bg-primary text-primary-foreground flex size-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold"
          >
            {initials(name)}
          </span>
          <span className="hidden min-w-0 flex-1 lg:block">
            <span className="block truncate text-sm font-medium">{name}</span>
            <span className="text-nav-muted block text-xs">{role}</span>
          </span>
          <ChevronsUpDown className="text-nav-muted hidden size-4 lg:block" aria-hidden />
          <span className="sr-only">Account menu for {name}</span>
        </DropdownMenuTrigger>
        <DropdownMenuContent side="top" align="start" className="w-60">
          <DropdownMenuLabel>
            <span className="text-foreground block text-sm">{name}</span>
            <span className="block">{role}</span>
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuLabel>Appearance</DropdownMenuLabel>
          <DropdownMenuRadioGroup value={current} onValueChange={choose}>
            <DropdownMenuRadioItem value="system">
              <Monitor aria-hidden /> System
            </DropdownMenuRadioItem>
            <DropdownMenuRadioItem value="light">
              <Sun aria-hidden /> Light
            </DropdownMenuRadioItem>
            <DropdownMenuRadioItem value="dark">
              <Moon aria-hidden /> Dark
            </DropdownMenuRadioItem>
          </DropdownMenuRadioGroup>
          <DropdownMenuSeparator />
          <DropdownMenuLabel>Density</DropdownMenuLabel>
          <DropdownMenuRadioGroup value={rows} onValueChange={chooseDensity}>
            <DropdownMenuRadioItem value="comfortable">
              <Rows2 aria-hidden /> Comfortable
            </DropdownMenuRadioItem>
            <DropdownMenuRadioItem value="compact">
              <Rows4 aria-hidden /> Compact
            </DropdownMenuRadioItem>
          </DropdownMenuRadioGroup>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => signOut.current?.requestSubmit()}>
            <LogOut aria-hidden /> Sign out
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </>
  );
}
