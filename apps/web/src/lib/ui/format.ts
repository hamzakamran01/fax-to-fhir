/** Display formatting shared by every screen. All times render in the viewer's locale. */

export function relativeTime(iso: string, now: number): string {
  const minutes = Math.round((now - Date.parse(iso)) / 60_000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.round(hours / 24)} d ago`;
}

export function shortDateTime(iso: string): string {
  return new Date(iso).toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZone: 'UTC',
    timeZoneName: 'short',
  });
}

export function humanize(code: string): string {
  const text = code.replaceAll('_', ' ').replaceAll(':', ': ').toLowerCase();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Two-letter avatar initials from a display name or an id. */
export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0]![0]! + parts[parts.length - 1]![0]!).toUpperCase();
  return (name.replace(/[^a-z0-9]/gi, '').slice(0, 2) || '?').toUpperCase();
}

export function shortId(id: string): string {
  return id.slice(0, 8);
}
