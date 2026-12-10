import { createContext, useContext } from "react";
import type { Actor } from "./api";

export const ActorsContext = createContext<Actor[]>([]);

export function Attribution({ label, id, showUnknown = false }: { label: string; id?: string | null; showUnknown?: boolean }) {
  const actors = useContext(ActorsContext);
  if (!id && !showUnknown) return null;
  const name = actors.find((actor) => actor.id === id)?.name ?? (id ? "unknown actor" : "Unknown");
  return <span className="muted">{label} {name}</span>;
}
