import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BrowseDetail } from "./BrowseDetail";
import { DownloadByHand } from "./DownloadByHand";
import { PrintablesAccount } from "./PrintablesAccount";
import { mockApi } from "../testing";

const DETAIL = { source: "makerworld", source_name: "MakerWorld", id: "5", name: "Frog", author: "ann", summary: "", description: "", images: [],
  url: "https://makerworld.com/models/5", files: [{ id: "1", type: "3mf", name: "frog.3mf", size: 1 }] };

describe("signing in where it is needed", () => {
  it("offers the login on the model page and carries on with the download", async () => {
    let inn = false;
    const calls = mockApi({ "GET /api/browse/makerworld/models/5": { body: DETAIL },
      "GET /api/library/pickup": { body: { here: false, watching: false, added: [], skipped: [] } },
      "GET /api/accounts/bambu": { body: { connected: false } },
      "POST /api/accounts/bambu/login": (init) => { inn = !!JSON.parse(init.body as string).code; return { body: { status: inn ? "ok" : "code_needed" } }; },
      "POST /api/browse/makerworld/import": () => inn ? { body: { model: { id: "m" }, duplicate: false } }
        : { status: 502, body: { detail: "MakerWorld only allows downloads when signed in" } } });
    const done = vi.fn();
    render(<BrowseDetail source="makerworld" id="5" onBack={() => {}} onImported={done} />);
    await userEvent.click(await screen.findByRole("button", { name: /^Add/ }));
    await userEvent.type(await screen.findByLabelText("Bambu e-mail"), "a@b.c");
    await userEvent.click(screen.getByRole("button", { name: "E-mail me a code" }));
    await userEvent.type(await screen.findByLabelText("Verification code"), "1");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    await waitFor(() => expect(done).toHaveBeenCalledWith("m"));
    expect(calls.filter((c) => c.url.endsWith("/import"))).toHaveLength(2);
  });

  it("picks the download up by itself on the PC that runs the app", async () => {
    mockApi({ "GET /api/library/pickup": { body: { here: true, watching: true, added: ["m1"], skipped: [] } },
      "POST /api/library/pickup": { body: { here: true, watching: true, added: [], skipped: [] } },
      "DELETE /api/library/pickup": { body: {} } });
    const added = vi.fn();
    render(<DownloadByHand site="Printables" url="https://x.test/" source="printables" id="5" busy={false} onPick={() => {}} onAdded={added} />);
    await screen.findByText(/by itself/);
    await userEvent.click(screen.getByRole("link", { name: "Open Printables" }));
    expect(await screen.findByText("Waiting for your download…")).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Show in library" }, { timeout: 4000 }));
    expect(added).toHaveBeenCalledWith(["m1"]);
  });

  it("asks before borrowing PrusaSlicer's sign-in link", async () => {
    const calls = mockApi({ "GET /api/accounts/printables": { body: { connected: false } },
      "POST /api/accounts/printables/start": (init) => ({ body: JSON.parse(init.body as string).borrow ? { url: "https://account.prusa3d.com/x" } : { ask: true } }) });
    render(<PrintablesAccount />);
    await userEvent.click(await screen.findByRole("button", { name: "Start sign-in" }));
    await userEvent.click(await screen.findByRole("button", { name: "Borrow it and continue" }));
    expect(await screen.findByRole("link", { name: "Open Prusa sign-in" })).toBeInTheDocument();
    expect(calls.filter((c) => c.url.endsWith("/start"))).toHaveLength(2);
  });
});
