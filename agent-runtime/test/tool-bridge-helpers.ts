import {
  createServer,
  type IncomingHttpHeaders,
  type IncomingMessage,
  type Server,
  type ServerResponse,
} from "node:http";

export interface MockToolRequest {
  method: string;
  path: string;
  headers: IncomingHttpHeaders;
  body: unknown;
}

export interface MockToolServerOptions {
  handler?: (request: MockToolRequest, response: ServerResponse) => void | Promise<void>;
}

export interface MockToolServer {
  baseUrl: string;
  requests: MockToolRequest[];
  /** Waits until at least `count` requests have been recorded. */
  waitForRequest: (count?: number, timeoutMs?: number) => Promise<MockToolRequest>;
  close: () => Promise<void>;
}

/**
 * Minimal `node:http` server for tool bridge tests. Tests never reach a real
 * backend: each request is recorded, then answered by the supplied handler.
 */
export async function startMockToolServer(
  options: MockToolServerOptions = {},
): Promise<MockToolServer> {
  const requests: MockToolRequest[] = [];

  const server: Server = createServer((request, response) => {
    void handle(request, response).catch(() => {
      if (!response.headersSent && !response.destroyed) {
        response.writeHead(500, { "Content-Type": "application/json" });
      }
      if (!response.writableEnded && !response.destroyed) {
        response.end(
          JSON.stringify({
            ok: false,
            error: { code: "mock_handler_failed", message: "mock handler failed" },
          }),
        );
      }
    });
  });

  async function handle(
    request: IncomingMessage,
    response: ServerResponse,
  ): Promise<void> {
    const chunks: Buffer[] = [];
    for await (const chunk of request) {
      chunks.push(typeof chunk === "string" ? Buffer.from(chunk) : chunk);
    }
    const rawBody = Buffer.concat(chunks).toString("utf8");
    const record: MockToolRequest = {
      method: request.method ?? "",
      path: new URL(request.url ?? "/", "http://localhost").pathname,
      headers: request.headers,
      body: rawBody === "" ? undefined : (JSON.parse(rawBody) as unknown),
    };
    requests.push(record);

    if (options.handler) {
      await options.handler(record, response);
      return;
    }

    respondJson(response, 200, { ok: true, result: { accepted: true } });
  }

  await new Promise<void>((resolve, reject) => {
    const onError = (error: Error): void => {
      server.off("listening", onListening);
      reject(error);
    };
    const onListening = (): void => {
      server.off("error", onError);
      resolve();
    };
    server.once("error", onError);
    server.once("listening", onListening);
    server.listen(0, "127.0.0.1");
  });

  const address = server.address();
  if (address === null || typeof address === "string") {
    throw new Error("mock tool server did not bind to a TCP port");
  }

  return {
    baseUrl: `http://127.0.0.1:${address.port}`,
    requests,
    waitForRequest: async (count = 1, timeoutMs = 2_000): Promise<MockToolRequest> => {
      const deadline = Date.now() + timeoutMs;
      while (Date.now() < deadline) {
        const request = requests[count - 1];
        if (request) {
          return request;
        }
        await delay(5);
      }
      throw new Error(`mock tool server did not receive ${count} request(s)`);
    },
    close: (): Promise<void> =>
      new Promise((resolve, reject) => {
        if (!server.listening) {
          resolve();
          return;
        }
        server.close((error) => {
          if (error) {
            reject(error);
            return;
          }
          resolve();
        });
        server.closeAllConnections();
      }),
  };
}

export function respondJson(
  response: ServerResponse,
  status: number,
  body: unknown,
): void {
  if (response.writableEnded || response.destroyed) {
    return;
  }
  const payload = JSON.stringify(body);
  response.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": Buffer.byteLength(payload),
  });
  response.end(payload);
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
