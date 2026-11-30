import { describe, expect, it } from "vitest";
import {
  DEFAULT_LLM_BASE_URL,
  createRuntimeProvider,
} from "../src/providers/models.js";

describe("createRuntimeProvider", () => {
  it("defaults to a fully local faux provider", () => {
    const provider = createRuntimeProvider({});

    expect(provider.kind).toBe("faux");
    expect(provider.faux).toBeDefined();
    expect(provider.model.id).toBe("runtime-faux-model");
    expect(provider.model.api).toBe("faux");
    expect(provider.models.getModel("runtime-faux", "runtime-faux-model")).toBe(
      provider.model,
    );
  });

  it("builds an openai-compatible provider from environment variables", () => {
    const provider = createRuntimeProvider({
      RUNTIME_PROVIDER: "openai-compatible",
      LLM_BASE_URL: "http://127.0.0.1:1234/v1/",
      LLM_API_KEY: "test-key",
      LLM_MODEL: "local-model",
    });

    expect(provider.kind).toBe("openai-compatible");
    expect(provider.faux).toBeUndefined();
    expect(provider.model).toMatchObject({
      id: "local-model",
      api: "openai-completions",
      provider: "openai-compatible",
      baseUrl: "http://127.0.0.1:1234/v1",
      reasoning: false,
      input: ["text"],
    });
    expect(provider.models.getModel("openai-compatible", "local-model")).toBe(
      provider.model,
    );
  });

  it("uses the documented default base URL", () => {
    const provider = createRuntimeProvider({
      RUNTIME_PROVIDER: "openai-compatible",
      LLM_API_KEY: "test-key",
      LLM_MODEL: "gpt-4o-mini",
    });

    expect(provider.model.baseUrl).toBe(DEFAULT_LLM_BASE_URL);
  });

  it.each([
    ["missing API key", { LLM_MODEL: "gpt-4o-mini" }, /LLM_API_KEY/],
    ["missing model", { LLM_API_KEY: "test-key" }, /LLM_MODEL/],
    [
      "empty API key",
      { LLM_API_KEY: "  ", LLM_MODEL: "gpt-4o-mini" },
      /LLM_API_KEY/,
    ],
    [
      "invalid base URL",
      {
        LLM_BASE_URL: "not a url",
        LLM_API_KEY: "test-key",
        LLM_MODEL: "gpt-4o-mini",
      },
      /LLM_BASE_URL/,
    ],
    [
      "non-http base URL",
      {
        LLM_BASE_URL: "ftp://localhost/v1",
        LLM_API_KEY: "test-key",
        LLM_MODEL: "gpt-4o-mini",
      },
      /LLM_BASE_URL/,
    ],
  ])("rejects openai-compatible with %s", (_label, env, error) => {
    expect(() =>
      createRuntimeProvider({ RUNTIME_PROVIDER: "openai-compatible", ...env }),
    ).toThrow(error);
  });

  it("rejects an unknown provider selection", () => {
    expect(() => createRuntimeProvider({ RUNTIME_PROVIDER: "ollama" })).toThrow(
      /RUNTIME_PROVIDER/,
    );
  });
});
