import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Browse } from "./Browse";
import { PrintablesAccount } from "./PrintablesAccount";
import { mockApi } from "../testing";

const ITEM = { source: "makerworld", id: "5", name: "Frog", author: "ann", thumbnail: null, downloads: 9 };
const SOURCES = [{ id: "makerworld", name: "MakerWorld", date_filter: true,
  sorts: [{ id: "foryou", name: "For You" }, { id: "trending", name: "Trending" }, { id: "", name: "Newest" }, { id: "downloadCount", name: "Most downloaded" }] }];
const routes = () => mockApi({
  "GET /api/browse/sources": { body: SOURCES },
  "GET /api/browse/makerworld/categories": { body: [{ id: "700", name: "Tools" }] },
  "GET /api/browse/makerworld/search": { body: { items: [ITEM], page: 1 } },
  "GET /api/browse/printables/search": { body: { items: [], page: 1 } } });

describe("Browse feeds", () => {
  beforeEach(() => localStorage.setItem("browse-source", "makerworld"));
  afterEach(() => localStorage.clear());

  it("shows For You, drops it for a date or category, and hides it while searching", async () => {
    const calls = routes();
    render(<Browse onOpen={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "For You" }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("sort=foryou"))).toBe(true));
    expect(screen.getByText("For You on MakerWorld")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Published"), "7");
    await waitFor(() => expect(calls.some((c) => c.url.includes("days=7") && !c.url.includes("sort=foryou"))).toBe(true));
    await userEvent.click(screen.getByRole("button", { name: "Trending" }));
    expect(screen.getByLabelText("Published")).toHaveValue("0");
    await userEvent.type(screen.getByLabelText("Search models"), "frog");
    expect(screen.queryByRole("button", { name: "For You" })).not.toBeInTheDocument();
    await waitFor(() => expect(calls.some((c) => c.url.includes("q=frog") && !c.url.includes("sort="))).toBe(true));
  });
});

describe("Printables account", () => {
  it("opens Prusa's page, then shows Signed in once the PC's helper has finished", async () => {
    let done = false;
    mockApi({ "GET /api/accounts/printables": () => ({ body: { connected: done } }),
      "POST /api/accounts/printables/start": { body: { url: "https://account.prusa3d.com/o/authorize/?x=1" } } });
    render(<PrintablesAccount />);
    await userEvent.click(await screen.findByRole("button", { name: "Start sign-in" }));
    expect(await screen.findByRole("link", { name: "Open Prusa sign-in" })).toHaveAttribute("href", "https://account.prusa3d.com/o/authorize/?x=1");
    done = true;
    expect(await screen.findByRole("button", { name: "Sign out" }, { timeout: 4000 })).toBeInTheDocument();
  });
});
