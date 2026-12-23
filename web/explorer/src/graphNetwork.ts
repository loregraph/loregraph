import type { Payload, QueryEngine } from "@arqlet/query";
import type { GraphNetwork, GraphNode, NodeKind } from "./api";

export const nodeKey = (node: GraphNode) => `${node.kind}/${node.id}`;

const cypherTypes = {
  revision: { label: "LearningRevision", property: "guidance" },
  evidence: { label: "Evidence", property: "source_id" },
  file: { label: "File", property: "path" },
  module: { label: "Module", property: "name" },
  topic: { label: "Topic", property: "name" },
} satisfies Record<NodeKind, { label: string; property: string }>;

export function queryGraph(engine: QueryEngine, network: GraphNetwork, statement: string): GraphNetwork {
  const properties: NonNullable<Payload["nodes"]> = {};
  const nodes = network.nodes.map((node) => {
    const id = nodeKey(node);
    const { label, property } = cypherTypes[node.kind];
    properties[id] = {
      [property]: node.label,
      ...(node.ref && { number: node.ref.revision, learning_id: node.ref.learning_id }),
    };
    return { id, kind: label, label: node.label, parentId: null };
  });
  const edges = network.relationships.map(({ source, target, relation }, index) => ({
    id: String(index), kind: relation, source, target,
  }));
  const loaded = engine.load({ nodes, edges }, { payload: { nodes: properties } });
  if (!loaded.ok) throw new Error(loaded.error);
  const result = engine.query(statement, { maxRows: 50_000, maxSteps: 2_000_000 });
  if (!result.ok) throw new Error(result.error);
  if (result.rowCount > 5_000) throw new Error("Query returned more than 5,000 rows. Add a LIMIT or narrow the match.");

  // Match the local explorer: edges include their endpoints; nodes alone include the links between them.
  const selected = new Set(result.nodes);
  const relationships = result.edges.length
    ? result.edges.map((id) => network.relationships[Number(id)])
    : network.relationships.filter(({ source, target }) => selected.has(source) && selected.has(target));
  for (const { source, target } of relationships) {
    selected.add(source);
    selected.add(target);
  }
  return { nodes: network.nodes.filter((node) => selected.has(nodeKey(node))), relationships };
}
