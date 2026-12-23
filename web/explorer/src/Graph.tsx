import { useCallback, useMemo, useState } from "react";
import {
  graphPath, sentenceCase, useResource, type GraphFocus, type GraphNetwork, type GraphNode, type GraphPage,
  type GraphRelationship, type Navigate, type NodeKind, type OpenGraph, type OpenRevision, type OpenTopic,
} from "./api";
import { Attribution } from "./Actors";
import { CypherEditor } from "./CypherEditor";
import { GraphCanvas, nodeTypes } from "./GraphCanvas";
import { nodeKey } from "./graphNetwork";
import { PreviewText, Prose } from "./Prose";
import { Badge } from "./Rule";
import { BlankState } from "./States";
import { TopicLinks } from "./TopicLinks";
import "./styles/graph.css";

const relationshipName = (relation: GraphRelationship) => sentenceCase(relation.toLowerCase());

function focusMatches(node: GraphNode, focus: GraphFocus) {
  if (node.kind !== focus.kind) return false;
  if (focus.kind === "revision") {
    return node.ref?.learning_id === focus.identifier && node.ref.revision === focus.revision;
  }
  return node.id === focus.identifier;
}

function readFocus(params: URLSearchParams): GraphFocus | null {
  const kind = params.get("node");
  const identifier = params.get("nodeId");
  if (!identifier) return null;
  if (kind === "file" || kind === "module" || kind === "evidence" || kind === "topic") return { kind, identifier };
  const revision = Number(params.get("nodeRevision"));
  return kind === "revision" && Number.isInteger(revision) && revision > 0
    ? { kind, identifier, revision }
    : null;
}

function toggle<T>(values: Set<T>, value: T) {
  const next = new Set(values);
  if (next.has(value)) next.delete(value);
  else next.add(value);
  return next;
}

function Network({ network, canvasKey, params, navigate, openGraph, openRevision, openTopic, version }: {
  network: GraphNetwork;
  canvasKey: number;
  params: URLSearchParams;
  navigate: Navigate;
  openGraph: OpenGraph;
  openRevision: OpenRevision;
  openTopic: OpenTopic;
  version: number;
}) {
  const [hiddenNodes, setHiddenNodes] = useState<Set<NodeKind>>(new Set());
  const [hiddenRelationships, setHiddenRelationships] = useState<Set<GraphRelationship>>(new Set());
  const [search, setSearch] = useState("");
  const focus = readFocus(params);
  const { byKey, nodeCounts, relationshipCounts } = useMemo(() => {
    const byKey = new Map<string, GraphNode>();
    const nodeCounts = new Map<NodeKind, number>();
    const relationshipCounts = new Map<GraphRelationship, number>();
    for (const node of network.nodes) {
      byKey.set(nodeKey(node), node);
      nodeCounts.set(node.kind, (nodeCounts.get(node.kind) ?? 0) + 1);
    }
    for (const { relation } of network.relationships) {
      relationshipCounts.set(relation, (relationshipCounts.get(relation) ?? 0) + 1);
    }
    return { byKey, nodeCounts, relationshipCounts };
  }, [network]);
  const visibleNodes = useMemo(() => new Set(
    network.nodes.flatMap((node) => hiddenNodes.has(node.kind) ? [] : [nodeKey(node)]),
  ), [network, hiddenNodes]);
  const visibleRelationships = useMemo(() => new Set(
    [...relationshipCounts.keys()].filter((relation) => !hiddenRelationships.has(relation)),
  ), [relationshipCounts, hiddenRelationships]);
  const edges = useMemo(() => network.relationships.filter(({ source, target, relation }) =>
    visibleNodes.has(source) && visibleNodes.has(target) && visibleRelationships.has(relation),
  ), [network, visibleNodes, visibleRelationships]);
  const selected = focus && network.nodes.find((node) => visibleNodes.has(nodeKey(node)) && focusMatches(node, focus));
  const selectedKey = selected ? nodeKey(selected) : undefined;
  const selectedRevision = selected ? selected.ref : null;
  const nodeDetails = useResource<GraphPage>(selected && selected.kind !== "topic" && focus ? graphPath(focus) : null, version);
  const details = nodeDetails.data?.details;
  const connections = edges.flatMap(({ source, target, relation }) => {
    if (source === selectedKey) return [{ key: target, relation, incoming: false }];
    if (target === selectedKey) return [{ key: source, relation, incoming: true }];
    return [];
  });
  const term = search.trim().toLowerCase();
  const matches = term
    ? network.nodes.filter((node) => visibleNodes.has(nodeKey(node)) && node.label.toLowerCase().includes(term))
    : [];
  const relationshipTypes = [...relationshipCounts.keys()].sort();

  const selectNode = useCallback((node: GraphNode) => {
    setSearch("");
    if (node.kind === "revision") {
      if (node.ref) openGraph({ kind: "revision", identifier: node.ref.learning_id, revision: node.ref.revision });
    } else {
      openGraph({ kind: node.kind, identifier: node.id });
    }
  }, [openGraph]);
  const clearSelection = useCallback(() =>
    navigate({ node: null, nodeId: null, nodeRevision: null }, true), [navigate]);

  return <>
    <div className="graph-workspace">
      <div className="graph-map">
        <GraphCanvas key={canvasKey} network={network} selected={selectedKey} {...{ visibleNodes, visibleRelationships, selectNode, clearSelection }} />
        <p className="muted graph-count" aria-live="polite">
          {visibleNodes.size} of {network.nodes.length} nodes, {edges.length} of {network.relationships.length} relationships
        </p>
      </div>
      <aside className="graph-sidebar" aria-label="Graph filters and selection">
        <section className="panel graph-filters">
          <label>Find a node
            <input type="search" placeholder="Search node names or guidance" value={search}
              onChange={(event) => setSearch(event.target.value)} />
          </label>
          {term && <ul className="graph-connections graph-results" aria-label="Matching graph nodes">
            {matches.map((node) => <li key={nodeKey(node)}>
              <button className="text-button" onClick={() => selectNode(node)}><PreviewText text={node.label} /></button>
            </li>)}
            {!matches.length && <li className="muted">No matching visible nodes.</li>}
          </ul>}
          <fieldset>
            <legend>Node types</legend>
            {Object.values(nodeTypes).map(({ kind, color, label }) => {
              const count = nodeCounts.get(kind);
              if (!count) return null;
              return <label className="graph-toggle" key={kind}>
                <input type="checkbox" checked={!hiddenNodes.has(kind)} onChange={() => setHiddenNodes((current) => toggle(current, kind))} />
                <span className="graph-swatch" style={{ backgroundColor: `var(${color})` }} />
                <span>{label}</span><span className="muted graph-total">{count}</span>
              </label>;
            })}
          </fieldset>
          {!!relationshipTypes.length && <fieldset>
            <legend>Relationships</legend>
            {relationshipTypes.map((relation) => <label className="graph-toggle" key={relation}>
              <input type="checkbox" checked={!hiddenRelationships.has(relation)} onChange={() => setHiddenRelationships((current) => toggle(current, relation))} />
              <span>{relationshipName(relation)}</span>
              <span className="muted graph-total">{relationshipCounts.get(relation)}</span>
            </label>)}
          </fieldset>}
        </section>
        {selected && <section className="panel graph-selection" aria-label="Selected node">
          <h2>{selected.kind === "revision" ? "Learning" : sentenceCase(selected.kind)}</h2>
          {selected.kind === "revision" ? <Prose text={selected.label} />
            : selected.kind === "topic" ? <div className="actions-row">
              <span>{selected.label}</span>
              <button className="text-button" onClick={() => openTopic(selected.id)}>Browse learnings</button>
            </div> : <code>{selected.label}</code>}
          {nodeDetails.error && <p className="error" role="alert">{nodeDetails.error}</p>}
          {details && <>
            {(selected.kind === "revision" || selected.kind === "evidence") && <p className="graph-attribution">
              <Attribution action={selected.kind === "revision" ? "Revision saved" : "Submitted"} id={details.attributed_to} showUnknown />
            </p>}
            {details.tags.length > 0 && <>
              <h3>Scope tags</h3>
              <div className="metadata">{details.tags.map((tag) => <Badge key={tag} value={tag} />)}</div>
            </>}
            {details.topics.length > 0 && <>
              <h3>Topics</h3>
              <TopicLinks topics={details.topics} openTopic={openTopic} />
            </>}
          </>}
          {selectedRevision && <button className="text-button" onClick={() => openRevision(selectedRevision)}>Open learning</button>}
          <h3>Connections</h3>
          {!connections.length && <p className="muted">No visible connections.</p>}
          <ul className="graph-connections">
            {connections.map(({ key, relation, incoming }) => {
              const node = byKey.get(key);
              return node && <li key={`${key}/${relation}/${incoming}`}>
                <span className="muted">{incoming ? "←" : "→"} {relationshipName(relation)}</span>
                <button className="text-button" onClick={() => selectNode(node)}><PreviewText text={node.label} /></button>
              </li>;
            })}
          </ul>
        </section>}
      </aside>
    </div>
  </>;
}

function EmptyGraph({ queried, busy, showFullGraph }: { queried: boolean; busy: boolean; showFullGraph: () => void }) {
  if (queried) return <BlankState as="div" title="Nothing to draw"
    actions={<button disabled={busy} onClick={showFullGraph}>Show full graph</button>}>
    The query ran, but it returned no nodes, relationships, or paths.
  </BlankState>;
  return <BlankState as="div" title="No graph yet">
    The graph fills in as agents save learnings with their evidence, files, modules, and topics.
  </BlankState>;
}

export function GraphView({ params, navigate, openGraph, openRevision, openTopic, version, refresh, queryNeo4j }: {
  params: URLSearchParams;
  navigate: Navigate;
  openGraph: OpenGraph;
  openRevision: OpenRevision;
  openTopic: OpenTopic;
  version: number;
  refresh: () => void;
  queryNeo4j: boolean;
}) {
  const { data, error } = useResource<GraphNetwork>("/graph/network", version);
  const [runningCypher, setRunningCypher] = useState(false);
  const [showCypher, setShowCypher] = useState(false);
  const [scene, setScene] = useState<{ result: GraphNetwork | null; id: number }>({ result: null, id: 0 });
  const querySource = queryNeo4j ? "neo4j" : data;
  const network = scene.result ?? data;
  function changeScene(result: GraphNetwork | null) {
    setScene((current) => ({ result, id: current.id + 1 }));
    navigate({ node: null, nodeId: null, nodeRevision: null }, true);
  }
  return <main className="graph-screen">
    <div className="screen-title">
      <h1>Graph</h1>
      {querySource && <div className="actions-row">
        {scene.result && <button disabled={runningCypher} onClick={() => changeScene(null)}>Show full graph</button>}
        <button type="button" className="toggle-button" aria-expanded={showCypher} aria-controls="cypher-query"
          onClick={() => setShowCypher((open) => !open)}>Query with Cypher</button>
      </div>}
    </div>
    {/* Hidden rather than unmounted, so a typed query survives closing the panel. */}
    {querySource && <div id="cypher-query" hidden={!showCypher}>
      <CypherEditor source={querySource} busy={runningCypher} setBusy={setRunningCypher} onResult={changeScene} />
    </div>}
    {error && !network && <BlankState as="div" problem title="Couldn't load the graph"
      actions={<button onClick={refresh}>Try again</button>}>{error}</BlankState>}
    {!network && !error && <p className="muted">Loading graph...</p>}
    {network && (network.nodes.length
      ? <Network network={network} canvasKey={scene.id} {...{ params, navigate, openGraph, openRevision, openTopic, version }} />
      : <EmptyGraph queried={scene.result !== null} busy={runningCypher} showFullGraph={() => changeScene(null)} />)}
  </main>;
}
