import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SpoolSheet } from "./SpoolSheet";
import { mockApi } from "../testing";

const SPOOL = { id: 4, name: "Black", material: "PLA", colour: "#000000", start_g: 1000, remaining_g: 600, tray_id: 1,
  archived: false, created: "x", price: null };

describe("SpoolSheet price", () => {
  it("saves the price paid with the spool", async () => {
    const calls = mockApi({ "PATCH /api/spools/4": { body: { ...SPOOL, price: 21.5 } } });
    render(<SpoolSheet spool={SPOOL} onClose={() => {}} />);
    await userEvent.type(screen.getByLabelText("Price paid (whole spool, optional)"), "21.5");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toMatchObject({ price: 21.5 }));
  });

  it("sends no price when the field is empty", async () => {
    const calls = mockApi({ "PATCH /api/spools/4": { body: SPOOL } });
    render(<SpoolSheet spool={SPOOL} onClose={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toMatchObject({ price: null }));
  });
});
