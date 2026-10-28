import type { ConversationSummary } from "./api";

export const MAX_TITLE_LENGTH = 80;

// The trimmed title to save, or null when it is blank or too long.
export function cleanTitle(value: string): string | null {
  const title = value.trim();
  return title && title.length <= MAX_TITLE_LENGTH ? title : null;
}

export function newestFirst(list: ConversationSummary[]): ConversationSummary[] {
  return [...list].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
}
