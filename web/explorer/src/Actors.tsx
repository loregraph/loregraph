import { createContext, useContext } from "react";
import type { Actor } from "./api";
import { Time } from "./Time";

export const ActorsContext = createContext<Actor[]>([]);
export const CurrentActorContext = createContext<Actor | null>(null);

function actorName(actors: Actor[], id: string | null | undefined, showUnknown: boolean) {
  if (!id) return showUnknown ? "Unknown" : null;
  const actor = actors.find((candidate) => candidate.id === id);
  if (!actor) return "unknown actor";
  // LoreGraph's own workers record service actors; readers only need to know the app did it.
  return actor.kind === "service" ? "LoreGraph" : actor.name;
}

export function Attribution({ action, id, at, showUnknown = false }: {
  action: string; id?: string | null; at?: string | null; showUnknown?: boolean;
}) {
  const actors = useContext(ActorsContext);
  const name = actorName(actors, id, showUnknown);
  if (!name && !at) return null;
  return <span className="muted">
    {action}{name && ` by ${name}`}{at && <>{name ? ", " : " "}<Time value={at} /></>}
  </span>;
}
