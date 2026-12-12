import { createContext, useContext } from "react";
import type { Actor } from "./api";
import { Time } from "./Time";

export const ActorsContext = createContext<Actor[]>([]);

function actorName(actors: Actor[], id: string) {
  const actor = actors.find((candidate) => candidate.id === id);
  if (!actor) return "unknown actor";
  // LoreGraph's own workers record service actors; readers only need to know the app did it.
  return actor.kind === "service" ? "LoreGraph" : actor.name;
}

export function Attribution({ action, id, at, showUnknown = false }: {
  action: string; id?: string | null; at?: string | null; showUnknown?: boolean;
}) {
  const actors = useContext(ActorsContext);
  const name = id ? actorName(actors, id) : showUnknown ? "Unknown" : null;
  if (!name && !at) return null;
  return <span className="muted">
    {action}{name && ` by ${name}`}{at && <>{name ? " · " : " "}<Time value={at} /></>}
  </span>;
}
