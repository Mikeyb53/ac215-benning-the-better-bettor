// Reads a server-sent-events stream (text/event-stream) from a fetch Response. The orchestrator's
// streaming endpoints send blocks like "event: delta\ndata: {...}\n\n"; network chunks can split a
// block anywhere, so text is buffered until a blank line ends each event.

export type ServerEvent = { event: string; data: unknown };

/** Splits buffered text into complete events, returning them and the unfinished remainder. */
export function parseEvents(buffer: string): { events: ServerEvent[]; rest: string } {
  const blocks = buffer.replace(/\r\n/g, "\n").split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: ServerEvent[] = [];
  for (const block of blocks) {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (data.length) events.push({ event, data: JSON.parse(data.join("\n")) });
  }
  return { events, rest };
}

/** Calls onEvent for each event in the response body, in order, until the stream ends. */
export async function readEvents(response: Response, onEvent: (e: ServerEvent) => void): Promise<void> {
  if (!response.body) return;
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    const parsed = parseEvents(buffer + value);
    buffer = parsed.rest;
    parsed.events.forEach(onEvent);
  }
  parseEvents(buffer + "\n\n").events.forEach(onEvent);
}
