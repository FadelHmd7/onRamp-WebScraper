import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuthProvider } from "../auth";
import { fakeApi, renderAt, signedIn } from "../test-utils";
import { UserMenu } from "./UserMenu";

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

function menuAs(role: "admin" | "viewer") {
  signedIn(role);
  fakeApi({ "/auth/me": { username: "ada", role } });
  renderAt(
    "/",
    <AuthProvider>
      <UserMenu />
      <button type="button">elsewhere</button>
    </AuthProvider>,
  );
}

describe("UserMenu", () => {
  it("opens on the avatar and closes on Escape, giving focus back", async () => {
    menuAs("admin");
    const trigger = await screen.findByRole("button", { name: /account menu/ });
    expect(trigger).toHaveAttribute("aria-expanded", "false");

    await userEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(/Can start crawls/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();

    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
    expect(trigger).toHaveFocus();
  });

  it("closes on a click outside", async () => {
    menuAs("viewer");
    await userEvent.click(await screen.findByRole("button", { name: /account menu/ }));
    expect(screen.getByText(/Admin actions are hidden/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "elsewhere" }));
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
  });
});
