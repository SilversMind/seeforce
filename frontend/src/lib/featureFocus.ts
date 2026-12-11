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

export function focusKeys(feature: CatalogueFeature | null, meta: ProjectMapMeta | undefined): Set<string> {
  const keys = new Set<string>();
  if (!feature) return keys;
  const systems = systemOfContainer(meta);
  const outside = outsideOfComponent(meta);
  for (const path of feature.components) {
    const match = COMPONENT_PATH.exec(path);
    if (!match) {
      keys.add(`system:${path.trim()}`);
      continue;
    }
    const [, name, parent] = match;
    // NOTE: a feature names components, so a level that draws none of them lights whatever encloses them instead.
    keys.add(`component:${name}|${parent}`);
    keys.add(`container:${parent}`);
    if (systems[parent]) keys.add(`system:${systems[parent]}`);
    for (const reached of outside[`${name}|${parent}`] ?? []) keys.add(`system:${reached}`);
  }
  return keys;
}

export function nodeFocusKey(data: Record<string, unknown>): string {
  const key = data.overlay_key as { node_type?: string; container_name?: string; node_name?: string } | undefined;
  if (!key?.node_name) return "";
  if (key.node_type === "component") return `component:${key.node_name}|${key.container_name ?? ""}`;
  if (key.node_type === "container") return `container:${key.node_name}`;
  return `system:${key.node_name}`;
}
