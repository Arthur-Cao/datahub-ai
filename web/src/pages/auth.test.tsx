import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { safeNext } from "../auth";
import { businessUser, mockApi, overviewFixture, renderApp, searchResult } from "../test/utils";

const overviewHandlers = {
  "/api/catalog/overview": () => ({ body: overviewFixture }),
  "/api/sync-runs": () => ({ body: { items: [] } }),
};

describe("sign-in", () => {
  it("sends a signed-out user to the login page and back to where they were going", async () => {
    let loggedIn = false;
    const fetchMock = mockApi({
      ...overviewHandlers,
      "/api/auth/me": () => (loggedIn ? { body: { user: businessUser } }
        : { status: 401, body: { error: { code: "UNAUTHENTICATED", message: "sign in required" } } }),
      "/api/auth/login": () => { loggedIn = true; return { body: { user: businessUser } }; },
    });
    const { location } = renderApp("/overview");
    expect(await screen.findByRole("heading", { name: /Sign in to DataHub/ })).toBeInTheDocument();
    expect(location.current).toBe("/login?next=%2Foverview");

    await userEvent.type(screen.getByLabelText("Username"), "jill.rhodes");
    await userEvent.type(screen.getByLabelText("Password"), "secret-password-1");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    await waitFor(() => expect(location.current).toBe("/overview"));
    const [, init] = fetchMock.mock.calls.find(([u]) => new URL(String(u)).pathname === "/api/auth/login")!;
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({ username: "jill.rhodes", password: "secret-password-1" });
    expect(await screen.findByText("jill.rhodes")).toBeInTheDocument();
  });

  it("shows a generic message and clears the password when sign-in fails", async () => {
    mockApi({
      "/api/auth/login": () => ({ status: 401, body: { error: { code: "INVALID_CREDENTIALS", message: "Invalid username or password" } } }),
    }, { user: null });
    const { location } = renderApp("/login");
    await userEvent.type(await screen.findByLabelText("Username"), "jill.rhodes");
    await userEvent.type(screen.getByLabelText("Password"), "wrong-password");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid username or password.");
    expect(screen.getByLabelText("Password")).toHaveValue("");
    expect(location.current).toBe("/login");
  });

  it("only returns to app-internal paths after sign-in (no open redirect)", () => {
    expect(safeNext("/tables/a.b.c?x=1#col-y")).toBe("/tables/a.b.c?x=1#col-y");
    for (const bad of [null, "", "https://evil.example", "//evil.example", "/\\evil.example", "javascript:alert(1)"]) {
      expect(safeNext(bad)).toBe("/");
    }
  });
});

describe("signed-in user", () => {
  it("shows who is signed in and signs out on the server", async () => {
    const fetchMock = mockApi({ ...overviewHandlers, "/api/auth/logout": () => ({ status: 204 }) });
    const { location } = renderApp("/overview");
    expect(await screen.findByText("jill.rhodes")).toBeInTheDocument();
    expect(screen.getByText("Business User · Supply Chain")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(location.current).toBe("/login"));
    const logout = fetchMock.mock.calls.find(([u]) => new URL(String(u)).pathname === "/api/auth/logout");
    expect(logout?.[1]?.method).toBe("POST");
  });

  it("returns to the login page when the session expires", async () => {
    mockApi({
      "/api/catalog/overview": () => ({ body: overviewFixture }),
      "/api/search": () => ({ status: 401, body: { error: { code: "UNAUTHENTICATED", message: "sign in required" } } }),
    });
    const { location } = renderApp("/?q=order");
    await waitFor(() => expect(location.current).toMatch(/^\/login\?next=/));
    expect(decodeURIComponent(location.current.split("next=")[1]!)).toBe("/?q=order");
  });

  it("tells a Data Engineer that restricted definitions are visible", async () => {
    mockApi({ "/api/catalog/overview": () => ({ body: overviewFixture }), "/api/search": () => ({ body: searchResult([]) }) },
            { user: { ...businessUser, username: "danielle.johnson", role: "DATA_ENGINEER", canSeeRestricted: true } });
    renderApp("/");
    expect(await screen.findByText(/signed in as Data Engineer \(can see restricted definitions\)/)).toBeInTheDocument();
  });
});
