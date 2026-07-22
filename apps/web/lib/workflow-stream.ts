export type StreamState = "connecting" | "live" | "reconnecting" | "polling" | "offline";

export type WorkflowStreamOptions = {
  onEvent: (data: unknown) => void;
  onState: (state: StreamState) => void;
  eventSourceFactory?: (url: string) => EventSource;
  poll?: () => Promise<unknown>;
  maxReconnects?: number;
  baseDelayMs?: number;
};

export function connectWorkflowStream(url: string, options: WorkflowStreamOptions) {
  const eventSourceFactory = options.eventSourceFactory ?? ((streamUrl: string) => new EventSource(streamUrl));
  const maxReconnects = options.maxReconnects ?? 3;
  const baseDelayMs = options.baseDelayMs ?? 750;
  let attempts = 0;
  let source: EventSource | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let closed = false;

  const connect = () => {
    if (closed) return;
    options.onState(attempts === 0 ? "connecting" : "reconnecting");
    source = eventSourceFactory(url);
    source.onopen = () => {
      attempts = 0;
      options.onState("live");
    };
    source.onmessage = (event) => {
      try {
        options.onEvent(JSON.parse(event.data));
      } catch {
        options.onEvent(event.data);
      }
    };
    source.onerror = () => {
      source?.close();
      source = null;
      attempts += 1;
      if (attempts <= maxReconnects) {
        options.onState("reconnecting");
        timer = setTimeout(connect, baseDelayMs * 2 ** (attempts - 1));
        return;
      }

      if (options.poll) {
        options.onState("polling");
        void options.poll().then(options.onEvent).catch(() => options.onState("offline"));
      } else {
        options.onState("offline");
      }
    };
  };

  connect();
  return () => {
    closed = true;
    source?.close();
    if (timer) clearTimeout(timer);
  };
}
