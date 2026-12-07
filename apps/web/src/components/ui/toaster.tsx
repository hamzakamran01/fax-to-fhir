'use client';

import { Toaster as Sonner } from 'sonner';

export function Toaster({ theme }: { theme: 'light' | 'dark' | 'system' }) {
  return (
    <Sonner
      theme={theme}
      position="bottom-right"
      closeButton
      toastOptions={{
        classNames: {
          toast: '!bg-surface !text-foreground !border-border !shadow-lg !rounded-lg',
          description: '!text-muted-foreground',
        },
      }}
    />
  );
}
