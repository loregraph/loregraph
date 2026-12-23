import { loadQueryEngine } from "@arqlet/query";
import type { GraphNetwork } from "./api";
import { queryGraph } from "./graphNetwork";

type Request = { network: GraphNetwork; statement: string };

self.onmessage = async ({ data }: MessageEvent<Request>) => {
  try {
    const engine = await loadQueryEngine();
    self.postMessage(queryGraph(engine, data.network, data.statement));
  } catch (error) {
    self.postMessage({ error: error instanceof Error ? error.message : "Could not run the query." });
  }
};
