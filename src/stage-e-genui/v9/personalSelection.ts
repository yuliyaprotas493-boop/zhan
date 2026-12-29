import type { DevelopmentScope } from "../development";
import type { PersonalIntake, PersonalPreview } from "../personalIntake";

export type Selection =
  | { kind: "preview"; item: PersonalPreview }
  | { kind: "unavailable" }
  | { kind: "unconfirmed"; ref: string; checked?: boolean }
  | { kind: "linked"; goal: string };

const validGoal = (id: string) => /^g-[a-f0-9]{10}$/.test(id);
// Keep only references while a request is in flight, even if the picker closes.
const pending = new WeakMap<PersonalIntake, Set<string>>();

function sameScope(item: PersonalPreview, scope?: DevelopmentScope) {
  return scope?.commissioned && item.sources === scope.sources &&
    item.files === scope.files && item.limit === scope.orders;
}

export async function readSelection(client: PersonalIntake, scope: DevelopmentScope | undefined,
  ref: string, checkOrder?: true | string): Promise<Selection> {
  const item = await client.preview(ref);
  if (item.ref !== ref || !sameScope(item, scope)) return { kind: "unavailable" };
  if (item.goalId !== undefined) {
    if (!validGoal(item.goalId) || (typeof checkOrder === "string" && item.goalId !== checkOrder))
      return { kind: "unavailable" };
  } else if (checkOrder || pending.get(client)?.has(ref)) {
    return { kind: "unconfirmed", ref, checked: checkOrder === true };
  }
  return { kind: "preview", item };
}

export async function issueSelection(client: PersonalIntake, scope: DevelopmentScope | undefined,
  item: PersonalPreview): Promise<Selection> {
  if (!sameScope(item, scope) || item.textIssue || item.goalId !== undefined || !Number.isSafeInteger(item.remaining) ||
      item.remaining <= 0 || item.remaining > item.limit) return { kind: "unavailable" };
  const refs = pending.get(client) ?? new Set<string>();
  const ref = item.ref;
  if (refs.has(ref)) return { kind: "unconfirmed", ref };
  pending.set(client, refs);
  refs.add(ref);
  try {
    const goal = await client.submit(item);
    if (validGoal(goal)) return { kind: "linked", goal };
  } catch {
    // The server may have created the order before the connection failed.
  } finally {
    refs.delete(ref);
  }
  return { kind: "unconfirmed", ref };
}
