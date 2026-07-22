import { afterEach, describe, expect, it, vi } from "vitest";

import { connectWorkflowStream, type StreamState } from "@/lib/workflow-stream";

type FakeSource = {
  onopen: (() => void) | null;
  onmessage: ((event: MessageEvent) => void) | null;
  onerror: (() => void) | null;
  close: ReturnType<typeof vi.fn>;
};

afterEach(() => vi.useRealTimers());

describe("workflow SSE connection", () => {
  it("reconnects with backoff, then uses the polling fallback", async () => {
    vi.useFakeTimers();
    const sources: FakeSource[] = [];
    const states: StreamState[] = [];
    const onEvent = vi.fn();
    const factory = vi.fn(() => {
      const source: FakeSource = { onopen: null, onmessage: null, onerror: null, close: vi.fn() };
      sources.push(source);
      return source as unknown as EventSource;
    });

    const disconnect = connectWorkflowStream("/events", {
      eventSourceFactory: factory,
      maxReconnects: 1,
      baseDelayMs: 10,
      onEvent,
      onState: (state) => states.push(state),
      poll: vi.fn().mockResolvedValue({ progress: 81 }),
    });

    sources[0].onerror?.();
    await vi.advanceTimersByTimeAsync(10);
    sources[1].onerror?.();
    await vi.runAllTimersAsync();

    expect(states).toEqual(expect.arrayContaining(["connecting", "reconnecting", "polling"]));
    expect(onEvent).toHaveBeenCalledWith({ progress: 81 });
    disconnect();
  });

  it("parses server messages and closes cleanly", () => {
    const source: FakeSource = { onopen: null, onmessage: null, onerror: null, close: vi.fn() };
    const onEvent = vi.fn();
    const disconnect = connectWorkflowStream("/events", {
      eventSourceFactory: () => source as unknown as EventSource,
      onEvent,
      onState: vi.fn(),
    });
    source.onopen?.();
    source.onmessage?.({ data: "{\"stage\":\"evaluating\"}" } as MessageEvent);
    disconnect();

    expect(onEvent).toHaveBeenCalledWith({ stage: "evaluating" });
    expect(source.close).toHaveBeenCalled();
  });
});
