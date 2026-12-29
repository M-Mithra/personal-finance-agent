// Online version: sends each API request to the app running in a web worker.
// Nothing here goes over the network except loading the app's own files.

type Reply = { id: number; status: number; text: string } | { id: number | null; error: string };

let worker: Worker | null = null;
let broken: string | null = null;
let lastId = 0;
const waiting = new Map<number, { resolve: (r: Response) => void; reject: (e: Error) => void }>();

function fail(message: string) {
  broken = message;
  for (const { reject } of waiting.values()) reject(new Error(message));
  waiting.clear();
}

function start(): Worker {
  const url = new URL(`online-worker.js?v=${import.meta.env.VITE_BUILD ?? ""}`, document.baseURI);
  const started = new Worker(url, { type: "module" });
  started.onerror = (e) => fail(e.message || "the app could not start");
  started.onmessage = ({ data }: MessageEvent<Reply>) => {
    if (data.id === null) return fail("error" in data ? data.error : "the app could not start");
    const request = waiting.get(data.id);
    waiting.delete(data.id);
    if ("error" in data) request?.reject(new Error(data.error));
    else request?.resolve(new Response(data.text, { status: data.status }));
  };
  return started;
}

export async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const body = init.body ? await new Response(init.body).arrayBuffer() : new ArrayBuffer(0);
  if (broken) throw new Error(broken);
  worker ??= start();
  const id = ++lastId;
  return new Promise((resolve, reject) => {
    waiting.set(id, { resolve, reject });
    worker!.postMessage({
      id, path, body, method: init.method ?? "GET", headers: (init.headers ?? {}) as Record<string, string>,
    }, [body]);
  });
}
