import { cn } from '@/lib/utils';

/**
 * The FaxToFHIR mark: a fax page whose lines resolve into a structured record
 * (three filled rows). Drawn in currentColor on a primary tile.
 */
export function LogoMark({ className, size = 32 }: { className?: string; size?: number }) {
  return (
    <span
      aria-hidden
      className={cn(
        'bg-primary text-primary-foreground inline-flex shrink-0 items-center justify-center rounded-lg shadow-sm',
        className,
      )}
      style={{ width: size, height: size }}
    >
      <svg viewBox="0 0 24 24" width={size * 0.62} height={size * 0.62} fill="none">
        <path
          d="M6 3.5h8.5L18 7v13.5H6z"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
        <path d="M14.5 3.5V7H18" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
        <path
          d="M8.5 10.5h3"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          opacity=".55"
        />
        <rect x="8.5" y="13" width="7" height="1.8" rx=".9" fill="currentColor" />
        <rect x="8.5" y="16.2" width="5" height="1.8" rx=".9" fill="currentColor" />
      </svg>
    </span>
  );
}

/** Mark plus wordmark; ``tone`` picks text colors for light surfaces or the dark rail. */
export function Logo({
  tone = 'surface',
  subtitle = 'Referral intake',
  compact = false,
}: {
  tone?: 'surface' | 'nav';
  subtitle?: string;
  compact?: boolean;
}) {
  return (
    <span className="flex items-center gap-2.5">
      <LogoMark />
      <span className={cn(compact && 'hidden lg:block')}>
        <span
          className={cn(
            'block text-sm leading-tight font-semibold tracking-tight',
            tone === 'nav' ? 'text-nav-foreground' : 'text-foreground',
          )}
        >
          FaxToFHIR
        </span>
        <span
          className={cn(
            'block text-[11px] leading-tight',
            tone === 'nav' ? 'text-nav-muted' : 'text-muted-foreground',
          )}
        >
          {subtitle}
        </span>
      </span>
    </span>
  );
}
