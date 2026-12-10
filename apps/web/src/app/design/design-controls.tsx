'use client';

import { Monitor, Moon, Sun } from 'lucide-react';
import { useState } from 'react';
import { SegmentedControl } from '@/components/ui/segmented-control';
import { applyPreference, type Density, type ThemePreference } from '@/lib/ui/theme';

/** Theme and density switches for previewing the system (initial values come from the cookies). */
export function DesignControls({
  initialTheme,
  initialDensity,
}: {
  initialTheme: ThemePreference;
  initialDensity: Density;
}) {
  const [theme, setTheme] = useState(initialTheme);
  const [density, setDensity] = useState(initialDensity);
  return (
    <div className="flex items-center gap-2">
      <SegmentedControl
        label="Theme"
        size="xs"
        value={theme}
        onChange={(v) => {
          setTheme(v);
          applyPreference('theme', v);
        }}
        segments={[
          { value: 'system', label: <Monitor aria-hidden />, title: 'System theme' },
          { value: 'light', label: <Sun aria-hidden />, title: 'Light theme' },
          { value: 'dark', label: <Moon aria-hidden />, title: 'Dark theme' },
        ]}
      />
      <SegmentedControl
        label="Density"
        size="xs"
        value={density}
        onChange={(v) => {
          setDensity(v);
          applyPreference('density', v);
        }}
        segments={[
          { value: 'comfortable', label: 'Comfortable' },
          { value: 'compact', label: 'Compact' },
        ]}
      />
    </div>
  );
}
