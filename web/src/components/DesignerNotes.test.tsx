import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DesignerNotes } from "./DesignerNotes";
import { mockApi } from "../testing";

const LONG = "Un grande potere porta con sé un portachiavi.\n\nDa assemblare e incollare.";
afterEach(() => vi.unstubAllGlobals());

describe("DesignerNotes", () => {
  it("shows the hints first, the designer's text folded, and a Translate link", async () => {
    mockApi({ "GET /api/library/models/m1/notes": { body: { title: "Keychain", designer: "DC93", text: LONG,
      hints: [{ id: "glue", label: "Glue the parts together" }, { id: "no_ams", label: "No multicolour unit needed (no AMS)" }] } } });
    render(<DesignerNotes modelId="m1" />);
    const card = await screen.findByRole("region", { name: "From the designer" });
    expect(card).toHaveTextContent("by DC93");
    expect(screen.getByText("Glue the parts together")).toBeInTheDocument();
    expect(screen.getByText("No multicolour unit needed (no AMS)")).toBeInTheDocument();
    expect(screen.getByTestId("designer-text")).toHaveClass("line-clamp-3");
    await userEvent.click(screen.getByRole("button", { name: "Show all" }));
    expect(screen.getByTestId("designer-text")).not.toHaveClass("line-clamp-3");
    const link = screen.getByRole("link", { name: "Translate" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("href")).toContain("translate.google.com");
    expect(decodeURIComponent(link.getAttribute("href")!)).toContain("Da assemblare e incollare.");
  });

  it("shows nothing when the file has no description", async () => {
    const calls = mockApi({ "GET /api/library/models/m1/notes": { body: { title: "", designer: "", text: "", hints: [] } } });
    const { container } = render(<DesignerNotes modelId="m1" />);
    await waitFor(() => expect(calls.length).toBe(1));
    expect(container).toBeEmptyDOMElement();
  });

  it("shows nothing when the notes cannot be loaded", async () => {
    const calls = mockApi({ "GET /api/library/models/m1/notes": { status: 500, body: { detail: "x" } } });
    const { container } = render(<DesignerNotes modelId="m1" />);
    await waitFor(() => expect(calls.length).toBe(1));
    expect(container).toBeEmptyDOMElement();
  });
});
