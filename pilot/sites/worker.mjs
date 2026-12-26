// Answers the three pilot tools over HTTP for a Worker. Invented data only. It has no access control: see pilot/README.md.

import {
  createMcpHandler, isJSONRPCNotification, isJSONRPCRequest, isJsonContentType, Server,
} from "@modelcontextprotocol/server";
import { createTools, InputError } from "./core.mjs";
import data from "./data.json" with { type: "json" };

const VERSION = "2026-07-28";
const BODY_LIMIT = 65536;
const LISTEN = "subscriptions/listen";
const INTERNAL_ERROR = -32603;
const UNSUPPORTED_VERSION = -32022;
// The only headers that are ever asked for, apart from `origin`. These go on to the SDK.
const PASSED_ON = ["content-type", "accept", "mcp-protocol-version", "mcp-method", "mcp-name"];
const MESSAGES = new Map([
  [-32700, "Parse error"],
  [-32600, "Invalid Request"],
  [-32601, "Method not found"],
  [-32602, "Invalid params"],
  [INTERNAL_ERROR, "Internal error"],
  [-32020, "Header mismatch"],
  [UNSUPPORTED_VERSION, "Unsupported protocol version"],
]);
const WITHOUT_ID = [-32700, -32600];

const tools = createTools(data); // throws unless the data declares itself invented

function callTool({ params }) {
  try {
    const result = tools.call(params.name, params.arguments ?? {});
    return { content: [{ type: "text", text: JSON.stringify(result) }], structuredContent: result };
  } catch (error) {
    const text = error instanceof InputError ? "INVALID_INPUT" : "UNAVAILABLE";
    return { content: [{ type: "text", text }], isError: true };
  }
}

/** One server for each request, so nothing of a request can stay. */
function createServer() {
  const server = new Server({ name: "tallinn-synthetic", version: "0.1.0" }, { capabilities: { tools: {} } });
  server.setRequestHandler("tools/list", () => ({ tools: tools.definitions }));
  server.setRequestHandler("tools/call", callTool);
  return server;
}

const protocol = createMcpHandler(createServer, {
  legacy: "reject",
  responseMode: "json",
  maxSubscriptions: 0, // the SDK then refuses every subscription; `answer` gives the refusal its usual form
  logger: {}, // without one the SDK writes to the console
});

function respond(status, json) {
  const headers = { "cache-control": "no-store" };
  if (status === 405) headers.allow = "POST";
  if (json === undefined) return new Response(null, { status, headers });
  headers["content-type"] = "application/json";
  return new Response(JSON.stringify(json), { status, headers });
}

/** An error with fixed text. Of the request it holds only the id and a requested version that is a date. */
function refuse(status, code, id = null, requested = undefined) {
  const error = { code, message: MESSAGES.get(code) };
  if (code === UNSUPPORTED_VERSION) {
    const dated = typeof requested === "string" && /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(requested);
    error.data = { supported: [VERSION], requested: dated ? requested : "unknown" };
  }
  return respond(status, { jsonrpc: "2.0", id: WITHOUT_ID.includes(code) ? null : id, error });
}

/** Return the bytes of the body, or null as soon as there is one byte too many. */
async function readBody(body) {
  const bytes = new Uint8Array(BODY_LIMIT);
  let length = 0;
  if (body !== null) {
    const reader = body.getReader();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (length + value.byteLength > BODY_LIMIT) {
        reader.cancel().catch(() => {}); // not awaited: the sender could delay it
        return null;
      }
      bytes.set(value, length);
      length += value.byteLength;
    }
  }
  return bytes.subarray(0, length);
}

function parse(bytes) {
  try {
    return JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
  } catch {
    return undefined;
  }
}

/** Let the SDK answer one message and return that answer without any text of the request. */
async function answer(url, passedOn, message) {
  const id = message.id ?? null;
  if (id !== null && message.method === "initialize") {
    return refuse(400, UNSUPPORTED_VERSION, id, message.params?.protocolVersion);
  }
  // The SDK gets a new request with the named headers. It takes the message from `parsedBody` and reads no body.
  const response = await protocol.fetch(new Request(url, { method: "POST", headers: passedOn }), { parsedBody: message });
  if (response.status === 202) return respond(202);
  const { result, error } = await response.json();
  if (error === undefined) return respond(response.status, { jsonrpc: "2.0", id, result });
  if (message.method === LISTEN && error.code === INTERNAL_ERROR) return refuse(404, -32601, id);
  if (!MESSAGES.has(error.code)) return refuse(500, INTERNAL_ERROR, id);
  return refuse(response.status, error.code, id, error.data?.requested);
}

async function serve(request) {
  const url = new URL(request.url);
  if (url.pathname !== "/mcp") return respond(404);
  if (request.method !== "POST") return respond(405);
  const origin = request.headers.get("origin");
  if (origin !== null && origin !== url.origin) return respond(403);
  const passedOn = {};
  for (const name of PASSED_ON) {
    const value = request.headers.get(name);
    if (value !== null) passedOn[name] = value;
  }
  if (!isJsonContentType(passedOn["content-type"])) return respond(415);
  const bytes = await readBody(request.body);
  if (bytes === null) return respond(413);
  const message = parse(bytes);
  if (message === undefined) return refuse(400, -32700);
  if (!isJSONRPCRequest(message) && !isJSONRPCNotification(message)) return refuse(400, -32600);
  return answer(url, passedOn, message);
}

export default {
  async fetch(request) {
    try {
      return await serve(request);
    } catch {
      return refuse(500, INTERNAL_ERROR);
    }
  },
};
