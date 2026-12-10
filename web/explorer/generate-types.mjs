import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import openapiTS, { astToString } from "openapi-typescript";

const schema = execFileSync("uv", ["run", "--locked", "--extra", "web", "python", "-c", `
import json

from pydantic import SecretStr

from loregraph.config import Settings
from loregraph.db import Database
from loregraph.learnings.store import LearningStore
from loregraph.web import create_web_app

settings = Settings.model_construct(neo4j_password=SecretStr("schema-only"))
print(json.dumps(create_web_app(LearningStore(Database(settings))).openapi()))
`], { cwd: new URL("../..", import.meta.url), encoding: "utf8" });
const types = "// Generated from FastAPI. Run npm run types:generate to update.\n"
  + astToString(await openapiTS(JSON.parse(schema)));
const destination = new URL("./src/schema.d.ts", import.meta.url);

if (process.argv.includes("--check")) {
  if (readFileSync(destination, "utf8") !== types) {
    console.error("Explorer API types are out of date. Run npm run types:generate.");
    process.exitCode = 1;
  }
} else {
  writeFileSync(destination, types);
}
