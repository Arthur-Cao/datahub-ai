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
    expect(within(section).getByText(/no language model is used/)).toBeInTheDocument();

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

  it("is linked from the navigation", async () => {
    mockApi({ "/api/assistant/ask": () => ({ body: answer }) });
    renderApp("/assistant");
    expect(await screen.findByRole("link", { name: "Assistant" })).toHaveAttribute("href", "/assistant");
  });
});
