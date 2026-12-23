import assert from "node:assert/strict";
import test from "node:test";
import { loadQueryEngine } from "@arqlet/query";
import { queryGraph } from "../src/graphNetwork.ts";

const revision = { kind: "revision", id: "r1", label: "Send receipts after commit.", ref: { learning_id: "l1", revision: 1 } };
const checkout = { kind: "module", id: "Checkout", label: "Checkout" };
const topic = { kind: "topic", id: "t1", label: "Payments" };
const scope = { source: "revision/r1", relation: "APPLIES_TO", target: "module/Checkout" };
const about = { source: "revision/r1", relation: "ABOUT", target: "topic/t1" };
const network = { nodes: [revision, checkout, topic], relationships: [scope, about] };

test("shared Cypher draws the editor example and includes both endpoints when returning only an edge", async () => {
  const engine = await loadQueryEngine();
  const match = "MATCH (r:LearningRevision)-[edge:APPLIES_TO]->(m:Module)";
  const expected = { nodes: [revision, checkout], relationships: [scope] };
  assert.deepEqual(queryGraph(engine, network, `${match}\nRETURN r, edge, m`), expected);
  assert.deepEqual(queryGraph(engine, network, `${match} RETURN edge`), expected);
});

test("paths and node-only results preserve explorer connections and learning references", async () => {
  const engine = await loadQueryEngine();
  const match = "MATCH p = (r:LearningRevision)-[:ABOUT]->(t:Topic) WHERE t.name = 'Payments'";
  const expected = { nodes: [revision, topic], relationships: [about] };
  assert.deepEqual(queryGraph(engine, network, `${match} RETURN p`), expected);
  assert.deepEqual(queryGraph(engine, network, `${match} RETURN r, t`), expected);
});

test("shared queries reject writes and can only match the loaded graph", async () => {
  const engine = await loadQueryEngine();
  assert.throws(() => queryGraph(engine, network, "MATCH (n) DELETE n"), /write/i);
  assert.deepEqual(queryGraph(engine, network, "MATCH (n:AuthMember) RETURN n"), { nodes: [], relationships: [] });
  assert.deepEqual(queryGraph(engine, network, "MATCH (n) RETURN n"), network);
});
