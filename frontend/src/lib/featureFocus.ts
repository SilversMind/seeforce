/** Which nodes a selected feature lights, keyed so any level can answer with what it draws. */
import type { CatalogueFeature, ProjectMapMeta } from "../services/api";

const COMPONENT_PATH = /^(.*?)\s*\(([^()]+)\)\s*$/;

function systemOfContainer(meta: ProjectMapMeta | undefined): Record<string, string> {
  const out: Record<string, string> = {};
  for (const system of meta?.source_json?.model?.softwareSystems ?? []) {
    for (const container of system.containers ?? []) out[container.name] = system.name;
  }
  return out;
}

/** The systems each component points at, so an external lights for the feature that reaches it, not for its container. */
function outsideOfComponent(meta: ProjectMapMeta | undefined): Record<string, string[]> {
  const systems = meta?.source_json?.model?.softwareSystems ?? [];
  const named: Record<string, string> = {};
  for (const system of systems) if (system.id) named[system.id] = system.name;
  const out: Record<string, string[]> = {};
  for (const system of systems) {
    for (const container of system.containers ?? []) {
      for (const component of container.components ?? []) {
        const reached = (component.relationships ?? [])
          .map((rel) => named[rel.destinationId ?? ""])
          .filter((name): name is string => Boolean(name));
        if (reached.length) out[`${component.name}|${container.name}`] = reached;
      }
    }
  }
  return out;
}

/** The keys one element path answers to, one per level, so a view lights whatever it actually draws. */
function levelKeys(path: string, systems: Record<string, string>): string[] {
  const match = COMPONENT_PATH.exec(path);
  if (!match) return [`system:${path.trim()}`];
  const [, name, parent] = match;
  const keys = [`component:${name}|${parent}`, `container:${parent}`];
  if (systems[parent]) keys.push(`system:${systems[parent]}`);
  return keys;
}

export function focusKeys(feature: CatalogueFeature | null, meta: ProjectMapMeta | undefined): Set<string> {
  const keys = new Set<string>();
  if (!feature) return keys;
  const systems = systemOfContainer(meta);
  const outside = outsideOfComponent(meta);
  for (const path of feature.components) {
    // NOTE: a feature names components, so a level that draws none of them lights whatever encloses them instead.
    for (const key of levelKeys(path, systems)) keys.add(key);
    const match = COMPONENT_PATH.exec(path);
    if (!match) continue;
    const [, name, parent] = match;
    for (const reached of outside[`${name}|${parent}`] ?? []) keys.add(`system:${reached}`);
  }
  return keys;
}

export interface StepMark {
  ordinal: number;
  description: string;
  comesBack?: string;
  reversed: boolean;
}

export interface StepOrdinals {
  nodes: Record<string, StepMark[]>;
  edges: Record<string, StepMark[]>;
}

export function edgeOrdinalKey(from: string, to: string): string {
  return `${from}\u2192${to}`;
}

/** Where each step's number lands on the current view: node keys for actions, edge keys for hops (FR-041, FR-042). */
export function stepOrdinals(
  feature: CatalogueFeature | null,
  meta: ProjectMapMeta | undefined,
  pathIndex = 0,
): StepOrdinals {
  const out: StepOrdinals = { nodes: {}, edges: {} };
  const path = feature?.paths?.[pathIndex];
  if (!path) return out;
  const systems = systemOfContainer(meta);

  path.steps.forEach((step, index) => {
    const mark = {
      ordinal: index + 1,
      description: step.description,
      comesBack: step.comes_back,
      reversed: Boolean(step.reversed),
    };
    if (step.kind === "action" && step.at) {
      for (const key of levelKeys(step.at, systems)) (out.nodes[key] ??= []).push(mark);
      return;
    }
    if (!step.from || !step.to) return;
    const from = levelKeys(step.from, systems);
    const to = levelKeys(step.to, systems);
    // NOTE: an external answers one key at every level, so the shorter list repeats its last entry.
    const at = (keys: string[], level: number) => keys[Math.min(level, keys.length - 1)];
    for (let level = 0; level < Math.max(from.length, to.length); level += 1) {
      const source = at(from, level);
      const dest = at(to, level);
      // Every step lands exactly once per level: on the edge it crosses, else on the node holding it.
      if (source === dest) (out.nodes[source] ??= []).push(mark);
      else (out.edges[edgeOrdinalKey(source, dest)] ??= []).push(mark);
    }
  });
  return out;
}

export function nodeFocusKey(data: Record<string, unknown>): string {
  const key = data.overlay_key as { node_type?: string; container_name?: string; node_name?: string } | undefined;
  if (!key?.node_name) return "";
  if (key.node_type === "component") return `component:${key.node_name}|${key.container_name ?? ""}`;
  if (key.node_type === "container") return `container:${key.node_name}`;
  return `system:${key.node_name}`;
}

const NODE_STEP_LINES = 3;

/** What a node or edge says while a feature is selected: its steps, numbered, in place of its own description. */
export function stepText(marks: StepMark[] | undefined, limit = NODE_STEP_LINES): string {
  if (!marks || marks.length === 0) return "";
  const shown = marks.slice(0, limit).map((m) => `${m.ordinal}. ${m.description}`);
  const rest = marks.length - shown.length;
  return [...shown, ...(rest > 0 ? [`+${rest} more step${rest > 1 ? "s" : ""} here`] : [])].join("\n");
}
