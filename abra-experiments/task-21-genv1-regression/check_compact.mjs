// Inject synthetic responses into the installed, lock-verified Pi. No network or model.
import assert from "node:assert/strict";
import { compact } from "../../../AbraNext/node_modules/@earendil-works/pi-coding-agent/dist/core/compaction/compaction.js";
import { SessionManager } from "../../../AbraNext/node_modules/@earendil-works/pi-coding-agent/dist/core/session-manager.js";

const cases = [
  ["text", "stop", [{ type: "text", text: "Keep the change." }], "visible"],
  ["thinking", "stop", [{ type: "thinking", thinking: "internal" }], "blank"],
  ["none", "stop", [], "blank"],
  ["space", "stop", [{ type: "text", text: "  " }], "blank"],
  ["error", "error", [], "failed"],
  ["length", "length", [{ type: "text", text: "partial" }], "token cap"],
  ["call", "stop", [{ type: "toolCall", name: "read", arguments: {} }], "tool"],
];
const results = {};
for (const split of [false, true]) {
  const rows = {};
  for (const [name, stopReason, content, expect] of cases) {
    const manager = SessionManager.inMemory();
    const msg = { role: "user", content: "Example.", timestamp: 1 };
    const firstKeptEntryId = manager.appendMessage(msg);
    const setup = {
      firstKeptEntryId,
      messagesToSummarize: split ? [] : [msg],
      turnPrefixMessages: split ? [msg] : [],
      isSplitTurn: split,
      tokensBefore: 1500,
      settings: { reserveTokens: 16384 },
      fileOps: { read: new Set(["a.ts"]), edited: new Set(), written: new Set() },
    };
    const reply = { role: "assistant", stopReason, content, usage: { input: 10, output: 2, totalTokens: 12 } };
    let calls = 0;
    const run = () => compact(setup, { maxTokens: 65536, reasoning: true }, "mock",
      undefined, undefined, undefined, "max", () => {
        calls++;
        return { result: async () => reply };
      });
    if (expect === "visible" || expect === "blank") {
      const { summary, details, usage } = await run();
      const prefix = split ? "No prior history.\n\n---\n\n**Turn Context (split turn):**\n\n" : "";
      const suffix = "\n\n<read-files>\na.ts\n</read-files>";
      assert.ok(summary.startsWith(prefix) && summary.endsWith(suffix));
      assert.equal(summary.slice(prefix.length, -suffix.length).trim(),
        expect === "visible" ? "Keep the change." : "");
      manager.appendCompaction(summary, firstKeptEntryId, setup.tokensBefore, details, false, usage);
      const [checkpoint, kept] = manager.buildSessionProjection().messages;
      assert.equal(checkpoint.role, "compactionSummary");
      assert.equal(checkpoint.summary, summary);
      assert.equal(kept.role, "user");
      rows[name] = expect;
    } else {
      await assert.rejects(run, new RegExp(expect));
      assert.equal(manager.buildSessionProjection().messages.length, 1);
      rows[name] = "rejected";
    }
    assert.equal(calls, 1);
  }
  results[split ? "prefix" : "history"] = rows;
}
console.log(JSON.stringify(results));
