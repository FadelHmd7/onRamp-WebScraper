/** How often the dashboard's panels refresh. */
export const REFRESH_MS = 3000;

export function message(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}
