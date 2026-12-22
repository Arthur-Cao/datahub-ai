import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { SensitivityBadge, StatusBadge } from "./Badges";
import { formatTotal, Pagination } from "./Pagination";

describe("badges", () => {
  it("labels each status and explains it on hover", () => {
    render(<StatusBadge status="DRIFTED" />);
    const badge = screen.getByText("Drifted");
    expect(badge).toHaveAttribute("title", expect.stringMatching(/differs from the approved definition/));
  });

  it("shows a dash when sensitivity is unknown", () => {
    render(<SensitivityBadge sensitivity={null} />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });
});

describe("pagination", () => {
  it("disables Previous on the first page and moves forward", async () => {
    const onPageChange = vi.fn();
    render(<Pagination page={1} pageSize={25} total={60} totalCapped={false} onPageChange={onPageChange} />);
    expect(screen.getByText("Page 1 of 3")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(onPageChange).toHaveBeenCalledWith(2);
  });

  it("disables Next on the last page", () => {
    render(<Pagination page={3} pageSize={25} total={60} totalCapped={false} onPageChange={() => {}} />);
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("formats capped and exact totals", () => {
    expect(formatTotal(10000, true)).toBe("10,000+ results");
    expect(formatTotal(1, false)).toBe("1 result");
    expect(formatTotal(0, false)).toBe("0 results");
  });
});
