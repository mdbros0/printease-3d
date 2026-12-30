import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ControlSheet } from "./ControlSheet";
import { IDLE, PRINTING } from "../fixtures";
import { mockApi } from "../testing";

const CAPS = { max_nozzle_c: 300, max_bed_c: 110, max_jog_mm: 50 };
afterEach(() => vi.unstubAllGlobals());

const sheet = (status = IDLE, initialTab: "motion" | "fans" | "speed" = "motion", caps = CAPS) =>
  render(<ControlSheet status={status} caps={caps} initialTab={initialTab} onClose={() => {}} />);

describe("ControlSheet", () => {
  it("every control posts a unique request_id", async () => {
    const calls = mockApi();
    sheet(IDLE, "speed");
    await userEvent.click(screen.getByRole("button", { name: "Sport" }));
    await userEvent.click(screen.getByRole("button", { name: "Sport" }));
    expect(calls.map((c) => c.url)).toEqual(["/api/control/speed", "/api/control/speed"]);
    expect(new Set(calls.map((c) => c.body.request_id)).size).toBe(2);
  });

  it("clamps temperatures to the caps before sending", async () => {
    const calls = mockApi();
    sheet(IDLE, "motion", { ...CAPS, max_nozzle_c: 250 });
    const nozzle = screen.getByLabelText("Nozzle °C");
    await userEvent.clear(nozzle);
    await userEvent.type(nozzle, "400");
    await userEvent.click(screen.getByRole("button", { name: "Set nozzle" }));
    expect(calls[0].body.params).toEqual({ nozzle: 250 });
  });

  it("steppers change the value by 5 without sending", async () => {
    const calls = mockApi();
    sheet();
    await userEvent.click(screen.getByRole("button", { name: "Raise nozzle" }));
    expect(screen.getByLabelText("Nozzle °C")).toHaveValue(5);
    expect(calls).toEqual([]);
  });

  it("shows the Gate's refusal", async () => {
    mockApi({ "POST /api/control/speed": { status: 503, body: { detail: "printer offline" } } });
    sheet(IDLE, "speed");
    await userEvent.click(screen.getByRole("button", { name: "Sport" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("printer offline");
  });

  it("home asks first, then warns the nozzle stays at 140", async () => {
    const calls = mockApi();
    sheet();
    await userEvent.click(screen.getByRole("button", { name: /home all/i }));
    expect(calls).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Yes, home" }));
    await waitFor(() => expect(calls.map((c) => c.url)).toEqual(["/api/control/home"]));
    expect(await screen.findByText(/140 °C/)).toBeInTheDocument();
  });

  it("jogs X by the chosen step", async () => {
    const calls = mockApi();
    sheet();
    await userEvent.click(screen.getByRole("button", { name: "10 mm" }));
    await userEvent.click(screen.getByRole("button", { name: "X +" }));
    expect(calls[0]).toMatchObject({ url: "/api/control/jog", body: { params: { axis: "x", mm: 10 } } });
  });

  it("movement is locked while printing", () => {
    mockApi();
    sheet(PRINTING);
    expect(screen.getByText("Movement is locked while printing")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "X +" })).toBeDisabled();
  });

  it("fans tab sends the slider value on release", async () => {
    const calls = mockApi();
    sheet(IDLE, "fans");
    const part = screen.getByLabelText("Part fan");
    await userEvent.click(part);
    await userEvent.keyboard("{ArrowRight}");
    await waitFor(() => expect(calls.some((c) => c.url === "/api/control/fans")).toBe(true));
  });

  it("chamber fan sends {name, percent} exactly once on release", async () => {
    const calls = mockApi();
    sheet(IDLE, "fans");
    const box = screen.getByRole("slider", { name: "Chamber fan" });
    box.focus();
    await userEvent.keyboard("{ArrowRight}");
    await waitFor(() => expect(calls.filter((c) => c.url === "/api/control/fans")).toHaveLength(1));
    const sent = calls.find((c) => c.url === "/api/control/fans")!;
    expect(sent.body.params.name).toBe("box_fan");
    expect(typeof sent.body.params.percent).toBe("number");
  });
});
