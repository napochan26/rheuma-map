// Runs the Worker's fetch() against a fake Claude API to check the tool loop and request shape.
import http from "node:http";
import { readFileSync } from "node:fs";
const root = new URL("../../", import.meta.url);
let calls = [];
const srv = http.createServer((req, res) => {
  let b = ""; req.on("data", d => b += d); req.on("end", () => {
    const body = JSON.parse(b); calls.push({ url: req.url, headers: req.headers, body });
    const reply = calls.length === 1
      ? { id: "m1", type: "message", role: "assistant", model: body.model, stop_reason: "tool_use", usage: { input_tokens: 1, output_tokens: 1 },
          content: [{ type: "tool_use", id: "tu1", name: "search_facilities", input: { specialty: "rheum", station: "新宿", radius_km: 2, limit: 3 } }] }
      : { id: "m2", type: "message", role: "assistant", model: body.model, stop_reason: "end_turn", usage: { input_tokens: 1, output_tokens: 1 },
          content: [{ type: "text", text: "新宿駅の近くでは [[F:" + JSON.parse(body.messages[2].content[0].content).facilities[0].ref.match(/\d+/)[0] + "]] があります。[[F:999999]]" }] };
    res.writeHead(200, { "content-type": "application/json" }); res.end(JSON.stringify(reply));
  });
}).listen(0);
await new Promise(r => srv.on("listening", r));
process.env.ANTHROPIC_BASE_URL = `http://127.0.0.1:${srv.address().port}`;
const { default: worker } = await import("../src/index.js");
const env = { ANTHROPIC_API_KEY: "test", MODEL: "claude-opus-5-5", RL: { limit: async () => ({ success: true }) } };
const req = (body, origin = "https://napochan26.github.io") => new Request("https://x.workers.dev/chat", { method: "POST", headers: { Origin: origin, "Content-Type": "application/json" }, body: JSON.stringify(body) });
let r = await worker.fetch(req({ messages: [{ role: "user", text: "新宿駅の近くでリウマチの先生" }] }), env);
const j = await r.json(); console.log(r.status, j);
console.log("calls", calls.length, calls[0].url, calls[0].headers["anthropic-beta"], Object.keys(calls[0].body), calls[0].body.fallbacks, calls[0].body.output_config);
if (!/\[\[F:\d+\]\]/.test(j.text) || /999999/.test(j.text)) throw new Error("ref filtering failed");
r = await worker.fetch(req({ messages: [{ role: "user", text: "hi" }] }, "https://evil.example"), env); console.log("bad origin", r.status);
srv.close(); console.log("ok");
