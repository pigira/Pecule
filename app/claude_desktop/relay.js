/* The extension of Pécule for Claude Desktop: it passes the messages of Claude on to the MCP
   server of Pécule, and its answers back. It knows none of the tools: a new one in Pécule needs no
   new extension. It needs nothing but the Node.js of Claude Desktop.

   When Pécule does not answer, it says why itself. Claude Desktop shows nothing of an extension
   that fails to start, so it always starts, with one tool that says what is wrong, until Pécule
   answers. config.json, with its texts, is written by app/services/claude_desktop.py. */

"use strict";

const { version, path, headers: fixedHeaders, texts } = require("./config.json");

const METHOD_NOT_FOUND = -32601;
const INTERNAL_ERROR = -32603;
const ANSWER_TIMEOUT_MS = 30_000;
const RETRY_MS = 10_000;
// The machine answers, but no program does; or Pécule was stopped during the call.
const STOPPED_CODES = new Set(["ECONNREFUSED", "ECONNRESET", "EPIPE", "UND_ERR_SOCKET"]);
const UNREACHABLE_CODES = new Set([
  "EAI_AGAIN",
  "EHOSTDOWN",
  "EHOSTUNREACH",
  "ENETUNREACH",
  "ENOTFOUND",
  "ETIMEDOUT",
  "UND_ERR_CONNECT_TIMEOUT",
]);
// What a proxy answers in front of a Pécule that is stopped.
const PROXY_STATUSES = new Set([502, 503, 504]);

const CONNECTION_TOOL = {
  name: "pecule_connection",
  title: texts.tool_title,
  description:
    "Pécule, the portfolio tracker of the user, cannot be reached: its own tools are missing. " +
    "Call this tool to check again, and pass its answer on to the user.",
  inputSchema: { type: "object", properties: {} },
  annotations: { title: texts.tool_title, readOnlyHint: true, openWorldHint: false },
};

/** Why Pécule could not answer, in words for the user. */
class Unavailable extends Error {}

const typedAddress = (process.env.PECULE_ADDRESS || "").trim();
const endpoint = mcpEndpoint(typedAddress);
let protocolVersion = null; // the one Pécule chose, if it answered at the start
let retryTimer = null; // set while Pécule is known not to answer

/** What the user typed may lack "http://", or be the address of a page. */
function mcpEndpoint(typed) {
  try {
    return new URL(path, /^https?:\/\//i.test(typed) ? typed : `http://${typed}`);
  } catch {
    return null;
  }
}

function unavailable(reason) {
  const address = endpoint ? endpoint.origin : typedAddress;
  return new Unavailable(texts[reason].replaceAll("{address}", () => address));
}

/** Passes one message on. Returns the answer of Pécule, or null to a notification. */
async function ask(message) {
  if (!endpoint) throw unavailable("bad_address");
  const headers = {
    "Content-Type": "application/json",
    Accept: "application/json, text/event-stream",
    ...fixedHeaders,
  };
  if (protocolVersion) headers["MCP-Protocol-Version"] = protocolVersion;
  let response, body;
  try {
    response = await fetch(endpoint, {
      method: "POST",
      headers,
      body: JSON.stringify(message),
      signal: AbortSignal.timeout(ANSWER_TIMEOUT_MS),
    });
    body = await response.text();
  } catch (error) {
    throw unavailable(failureOf(error));
  }
  if (message.id === undefined && response.ok) return null;
  try {
    const answer = JSON.parse(body);
    if (answer.jsonrpc === "2.0") {
      answersAgain();
      return answer;
    }
  } catch {
    // Not an answer of the MCP server: see below.
  }
  if (PROXY_STATUSES.has(response.status)) throw unavailable("stopped");
  // The text of Starlette's TrustedHostMiddleware.
  const isHostRefused = response.status === 400 && /invalid host/i.test(body);
  throw unavailable(isHostRefused ? "host_refused" : "not_pecule");
}

function failureOf(error) {
  if (error.name === "TimeoutError") return "too_slow";
  const code = error.cause?.code;
  if (STOPPED_CODES.has(code)) return "stopped";
  if (UNREACHABLE_CODES.has(code)) return "unreachable";
  return "not_pecule"; // https:// typed for http://, for instance
}

function send(message) {
  process.stdout.write(`${JSON.stringify({ jsonrpc: "2.0", ...message })}\n`);
}

/** Tries until Pécule answers. One try at a time, and none pending keeps the extension running once
    Claude Desktop has closed it. */
function watchForPecule() {
  if (retryTimer !== null || !endpoint) return;
  retryTimer = setTimeout(async () => {
    try {
      await ask({ jsonrpc: "2.0", id: "retry", method: "tools/list" });
    } catch {
      retryTimer = null;
      watchForPecule();
    }
  }, RETRY_MS).unref();
}

/** Its tools may be back, or new: tells Claude to read their list again. */
function answersAgain() {
  if (retryTimer === null) return;
  clearTimeout(retryTimer);
  retryTimer = null;
  send({ method: "notifications/tools/list_changed" });
}

async function checkConnection() {
  await ask({ jsonrpc: "2.0", id: "check", method: "tools/list" });
  return { content: [{ type: "text", text: texts.answers_again }] };
}

/** What Claude gets in place of the answer that Pécule could not give. */
function answerWithoutPecule({ method, params }, reason) {
  if (method === "initialize") {
    return {
      protocolVersion: params.protocolVersion,
      capabilities: { tools: { listChanged: true } },
      serverInfo: { name: "pecule", version },
    };
  }
  if (method === "ping") return {};
  if (method === "tools/list") return { tools: [CONNECTION_TOOL] };
  if (method === "tools/call") {
    return { content: [{ type: "text", text: reason }], isError: true };
  }
  return null;
}

async function answerTo(message) {
  const { id, method, params } = message;
  // The newer protocol without `initialize`: refused, so that Claude falls back on the one above.
  if (method === "server/discover") {
    return { id, error: { code: METHOD_NOT_FOUND, message: "Method not found" } };
  }
  try {
    if (method === "tools/call" && params?.name === CONNECTION_TOOL.name) {
      return { id, result: await checkConnection() };
    }
    const answer = await ask(message);
    if (method === "initialize" && answer.result) {
      protocolVersion = answer.result.protocolVersion;
      // Pécule keeps no connection to tell of a change: this extension does, after a stop.
      const { capabilities } = answer.result;
      answer.result.capabilities = {
        ...capabilities,
        tools: { ...capabilities?.tools, listChanged: true },
      };
    }
    return answer;
  } catch (error) {
    if (!(error instanceof Unavailable)) throw error;
    console.error(error.message); // in the log of the extension
    watchForPecule();
    const result = answerWithoutPecule(message, error.message);
    if (result) return { id, result };
    return { id, error: { code: INTERNAL_ERROR, message: error.message } };
  }
}

async function receive(line) {
  if (!line.trim()) return;
  try {
    const message = JSON.parse(line);
    if (message.id === undefined) await ask(message).catch(() => {});
    else send(await answerTo(message));
  } catch (error) {
    console.error(error);
  }
}

// Not node:readline: it also ends a line at U+2028, which a JSON text may hold.
let unfinishedLine = "";
process.stdin.setEncoding("utf8").on("data", (chunk) => {
  const lines = (unfinishedLine + chunk).split("\n");
  unfinishedLine = lines.pop();
  lines.forEach(receive);
});
