import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Jog } from "./Jog";
import { IDLE, PRINTING } from "../fixtures";
import { mockApi } from "../testing";

afterEach(() => vi.unstubAllGlobals());

describe("Jog", () => {
  it("is disabled with a reason while printing", () => {
    render(<Jog status={PRINTING} maxMm={50} />);
    expect(screen.getByText(/while printing/i)).toBeInTheDocument();
    for (const b of screen.getAllByRole("button")) expect(b).toBeDisabled();
  });

  it("is disabled while paused too", () => {
    render(<Jog status={{ ...PRINTING, state: "paused" }} maxMm={50} />);
    for (const b of screen.getAllByRole("button")) expect(b).toBeDisabled();
  });

  it("needs homing before moving, but Home works", () => {
    render(<Jog status={{ ...IDLE, homed_axes: "" }} maxMm={50} />);
    expect(screen.getByText(/home first/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bed up" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "X +" })).toBeDisabled();
    expect(screen.getByRole("button", { name: /home all/i })).toBeEnabled();
  });

  it("with only X/Y homed, X/Y move and the bed stays locked", () => {
    render(<Jog status={{ ...IDLE, homed_axes: "xy" }} maxMm={50} />);
    expect(screen.getByRole("button", { name: "X +" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Bed up" })).toBeDisabled();
  });

  it("jogs by the chosen step; bed up is Z minus on the CC2", async () => {
    const calls = mockApi();
    render(<Jog status={IDLE} maxMm={50} />);
    await userEvent.click(screen.getByRole("button", { name: "10 mm" }));
    await userEvent.click(screen.getByRole("button", { name: "Bed up" }));
    await userEvent.click(screen.getByRole("button", { name: "Bed down" }));
    await userEvent.click(screen.getByRole("button", { name: "0.1 mm" }));
    await userEvent.click(screen.getByRole("button", { name: "X −" }));
    expect(calls.map((c) => [c.url, c.body.params])).toEqual([
      ["/api/control/jog", { axis: "z", mm: -10 }], ["/api/control/jog", { axis: "z", mm: 10 }],
      ["/api/control/jog", { axis: "x", mm: -0.1 }]]);
  });

  it.each([["Home X/Y", "xy"], ["Home bed (Z)", "z"], ["Home all", "xyz"]])(
    "%s asks first, then homes %s", async (label, axes) => {
      const calls = mockApi();
      render(<Jog status={IDLE} maxMm={50} />);
      await userEvent.click(screen.getByRole("button", { name: label }));
      expect(calls).toEqual([]);
      await userEvent.click(screen.getByRole("button", { name: "Yes, home" }));
      expect(calls[0]).toMatchObject({ url: "/api/control/home", body: { params: { axes } } });
    });
});
