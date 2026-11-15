import { describe, expect, it } from "vitest";
import { parseEvents, readEvents } from "./sse";

describe("server-sent events", () => {
  it("parses complete events and keeps the unfinished one for later", () => {
    const { events, rest } = parseEvents('event: delta\ndata: {"text":"Hi"}\n\nevent: done\ndata: {}\n\nevent: del');
    expect(events).toEqual([{ event: "delta", data: { text: "Hi" } }, { event: "done", data: {} }]);
    expect(rest).toBe("event: del");
  });

  it("handles Windows line endings and data without an event name", () => {
    expect(parseEvents('data: {"a":1}\r\n\r\n').events).toEqual([{ event: "message", data: { a: 1 } }]);
  });

  it("reassembles events split across network chunks", async () => {
    const chunks = ["event: delta\nda", 'ta: {"text":"Ohio "}\n', '\nevent: delta\ndata: {"text":"State"}\n\n', "event: done\ndata: {}"];
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        chunks.forEach((c) => controller.enqueue(new TextEncoder().encode(c)));
        controller.close();
      },
    });
    const seen: unknown[] = [];
    await readEvents(new Response(body), (e) => seen.push(e));
    expect(seen).toEqual([
      { event: "delta", data: { text: "Ohio " } },
      { event: "delta", data: { text: "State" } },
      { event: "done", data: {} },
    ]);
  });
});
