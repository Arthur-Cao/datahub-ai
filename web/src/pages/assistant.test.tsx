import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { AssistantAnswer } from "../api/types";
import { mockApi, renderApp } from "../test/utils";

const answer: AssistantAnswer = {
  behaviour: "ANSWER",
  answer: "[1] Order Amount (ecommerce_dev.sales.customer_order.order_amount): Total order value.\n"
          + "[2] Customer Order (ecommerce_dev.sales.customer_order): One row per order.",
  citations: [
    { ref: 1, objectType: "COLUMN", fullName: "ecommerce_dev.sales.customer_order.order_amount",
      tableFullName: "ecommerce_dev.sales.customer_order", businessName: "Order Amount", score: 0.71 },
    { ref: 2, objectType: "TABLE", fullName: "ecommerce_dev.sales.customer_order",
      tableFullName: "ecommerce_dev.sales.customer_order", businessName: "Customer Order", score: 0.6 },
  ],
  embeddingModel: "mock-hash-384-v1",
  embeddingLabel: "Simulated lexical embedding",
  answerer: "mock-extractive",
};

describe("assistant page", () => {
  it("sends the question and shows the answer with linked sources and the simulated label", async () => {
    const fetchMock = mockApi({ "/api/assistant/ask": () => ({ body: answer }) });
    renderApp("/assistant");
    const user = userEvent.setup();
    const ask = await screen.findByRole("button", { name: "Ask" });
    expect(ask).toBeDisabled();
    await user.type(screen.getByLabelText("Question"), "  order amount  ");
    await user.click(ask);

    const section = await screen.findByRole("region", { name: "Assistant answer" });
    expect(within(section).getByText("Answer")).toBeInTheDocument();
    expect(within(section).getByRole("link", { name: "Order Amount" }))
      .toHaveAttribute("href", "/tables/ecommerce_dev.sales.customer_order#col-order_amount");
    expect(within(section).getByRole("link", { name: "Customer Order" }))
      .toHaveAttribute("href", "/tables/ecommerce_dev.sales.customer_order");
    expect(within(section).getByText(/lexical mock embeddings/)).toBeInTheDocument();
    expect(within(section).getByText(/no language model writes the answer/)).toBeInTheDocument();

    const call = fetchMock.mock.calls.find(([u]) => new URL(String(u)).pathname === "/api/assistant/ask")!;
    expect(JSON.parse(String(call[1]!.body))).toEqual({ question: "order amount" });   // no user id, trimmed
  });

  it("shows when nothing was found, and API errors", async () => {
    mockApi({ "/api/assistant/ask": () => ({ body: { ...answer, behaviour: "NO_ANSWER", citations: [],
                                                     answer: "I could not find this in the catalog metadata." } }) });
    const { unmount } = renderApp("/assistant");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /refund reason/ }));
    expect(await screen.findByText("Not found")).toBeInTheDocument();
    expect(screen.queryByText("Sources")).toBeNull();
    unmount();

    mockApi({ "/api/assistant/ask": () => ({ status: 400, body: { error: { code: "VALIDATION_ERROR", message: "question too long" } } }) });
    renderApp("/assistant");
    await user.type(await screen.findByLabelText("Question"), "abc");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("question too long");
  });

  it("names the local embedding model when the API uses it", async () => {
    mockApi({ "/api/assistant/ask": () => ({ body: { ...answer, embeddingModel: "all-MiniLM-L6-v2@1110a24",
                                                     embeddingLabel: "Local sentence-embedding model" } }) });
    renderApp("/assistant");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Question"), "order amount");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByText(/local sentence-embedding model \(all-MiniLM-L6-v2@1110a24\), running locally/))
      .toBeInTheDocument();
    expect(screen.queryByText(/lexical mock embeddings/)).toBeNull();
  });

  it("offers no summary button when the API has no local LLM", async () => {
    mockApi({ "/api/assistant/ask": () => ({ body: { ...answer, llmModel: null } }) });
    renderApp("/assistant");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Question"), "order amount");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    await screen.findByRole("region", { name: "Assistant answer" });
    expect(screen.queryByRole("button", { name: /Write a summary/ })).toBeNull();
  });

  it("writes a local-LLM summary on request, labelled, with the quoted definitions kept", async () => {
    const generated = "Order Amount is the total order value [1].";
    const fetchMock = mockApi({
      "/api/assistant/ask": () => ({ body: { ...answer, llmModel: "qwen2.5:1.5b-instruct" } }),
      "/api/assistant/summarize": () => ({ body: { ...answer, llmModel: "qwen2.5:1.5b-instruct",
        generation: { status: "OK", text: generated, model: "qwen2.5:1.5b-instruct", ms: 9000 } } }),
    });
    renderApp("/assistant");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Question"), " order amount ");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    await user.click(await screen.findByRole("button", { name: "Write a summary (local LLM)" }));

    const summary = await screen.findByRole("group", { name: "Local LLM summary" });
    expect(within(summary).getByText(generated)).toBeInTheDocument();
    expect(within(summary).getByText(/Generated by a local LLM \(qwen2.5:1.5b-instruct, on this machine\)/))
      .toBeInTheDocument();
    expect(screen.getByText(/Total order value/)).toBeInTheDocument();          // extractive answer still shown
    expect(screen.queryByRole("button", { name: /Write a summary/ })).toBeNull();
    const call = fetchMock.mock.calls.find(([u]) => new URL(String(u)).pathname === "/api/assistant/summarize")!;
    expect(JSON.parse(String(call[1]!.body))).toEqual({ question: "order amount" });
  });

  it("explains a rejected or failed summary and keeps the extractive answer", async () => {
    mockApi({
      "/api/assistant/ask": () => ({ body: { ...answer, llmModel: "qwen2.5:1.5b-instruct" } }),
      "/api/assistant/summarize": () => ({ body: { ...answer, llmModel: "qwen2.5:1.5b-instruct",
        generation: { status: "REJECTED", text: null, model: "qwen2.5:1.5b-instruct", ms: 8000,
                      reason: "a sentence has no citation" } } }),
    });
    renderApp("/assistant");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Question"), "order amount");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    await user.click(await screen.findByRole("button", { name: "Write a summary (local LLM)" }));
    expect(await screen.findByRole("status")).toHaveTextContent("not used (a sentence has no citation)");
    expect(screen.queryByRole("group", { name: "Local LLM summary" })).toBeNull();
    expect(screen.getByText(/Total order value/)).toBeInTheDocument();
  });

  it("is linked from the navigation", async () => {
    mockApi({ "/api/assistant/ask": () => ({ body: answer }) });
    renderApp("/assistant");
    expect(await screen.findByRole("link", { name: "Assistant" })).toHaveAttribute("href", "/assistant");
  });
});
