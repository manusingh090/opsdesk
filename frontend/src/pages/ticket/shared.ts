import { createContext } from "react";

/** Runs an action on the ticket (POST/PATCH under /tickets/{id}); true when it succeeded. */
export type Act = (path: string, body?: unknown, method?: string, idempotencyKey?: string) => Promise<boolean>;

/** Where a link to another ticket goes: the full page, or the queue's right-hand pane when embedded there. */
export const CaseHref = createContext<(id: number) => string>((id) => `/tickets/${id}`);
