/**
 * The request's clock, read once on the server and passed down as a prop, so
 * server and client render the same SLA labels.
 */
export function requestTime(): number {
  return Date.now();
}
