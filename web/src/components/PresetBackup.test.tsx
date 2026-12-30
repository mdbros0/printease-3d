import { afterEach, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { PresetBackup } from "./PresetBackup";

afterEach(() => vi.unstubAllGlobals());

it("imports a file and reports added, renamed and skipped", async () => {
  const f = vi.fn(async () => new Response(JSON.stringify({ added: 3, renamed: 1, skipped: 2, problems: ["Bad: unknown override nope"] }), { status: 200, headers: { "content-type": "application/json" } }));
  vi.stubGlobal("fetch", f);
  render(<PresetBackup />);
  const file = new File([JSON.stringify({ format: 1, app: "printhub" })], "p.json", { type: "application/json" });
  fireEvent.change(screen.getByLabelText("Presets file"), { target: { files: [file] } });
  const s = await screen.findByRole("status");
  expect(s.textContent).toContain("3 added, 1 renamed, 2 skipped");
  expect(JSON.parse(String((f.mock.calls[0] as unknown[])[1] && ((f.mock.calls[0] as unknown[])[1] as RequestInit).body))).toEqual({ format: 1, app: "printhub" });
});

it("refuses a file that is not JSON", async () => {
  vi.stubGlobal("fetch", vi.fn());
  render(<PresetBackup />);
  fireEvent.change(screen.getByLabelText("Presets file"), { target: { files: [new File(["nope"], "x.json")] } });
  await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("not a PrintEase 3D presets file"));
});

it("format 2 asks before overwriting, then restores server data and local settings", async () => {
  localStorage.clear();
  const f = vi.fn(async () => new Response(JSON.stringify({ added: 0, renamed: 0, skipped: 0, problems: [], spools: 2, history: 1 }), { status: 200, headers: { "content-type": "application/json" } }));
  vi.stubGlobal("fetch", f);
  render(<PresetBackup />);
  const body = { format: 2, app: "printhub", spools: [], local: { "printhub.favourites": '["m1"]', "printhub.token": "EVIL" } };
  fireEvent.change(screen.getByLabelText("Presets file"), { target: { files: [new File([JSON.stringify(body)], "b.json")] } });
  const dlg = await screen.findByRole("dialog", { name: /restore/i });
  expect(f).not.toHaveBeenCalled();                       // nothing happens before the answer
  expect(localStorage.getItem("printhub.favourites")).toBeNull();
  fireEvent.click(within(dlg).getByRole("button", { name: "Restore" }));
  const s = await screen.findByRole("status");
  expect(s.textContent).toContain("2 spools");
  expect(localStorage.getItem("printhub.favourites")).toBe('["m1"]');
  expect(localStorage.getItem("printhub.token")).toBeNull();
  const sent = JSON.parse(String(((f.mock.calls[0] as unknown[])[1] as RequestInit).body));
  expect(sent.local).toBeUndefined();                     // device settings never go to the server
});

it("cancelling the confirmation changes nothing", async () => {
  localStorage.clear();
  const f = vi.fn();
  vi.stubGlobal("fetch", f);
  render(<PresetBackup />);
  const body = { format: 2, app: "printhub", spools: [], local: { "printhub.favourites": '["m1"]' } };
  fireEvent.change(screen.getByLabelText("Presets file"), { target: { files: [new File([JSON.stringify(body)], "b.json")] } });
  const dlg = await screen.findByRole("dialog", { name: /restore/i });
  fireEvent.click(within(dlg).getByRole("button", { name: "Cancel" }));
  expect(f).not.toHaveBeenCalled();
  expect(localStorage.getItem("printhub.favourites")).toBeNull();
});

it("refuses a backup from a newer format", async () => {
  vi.stubGlobal("fetch", vi.fn());
  render(<PresetBackup />);
  fireEvent.change(screen.getByLabelText("Presets file"), { target: { files: [new File([JSON.stringify({ format: 9, app: "printhub" })], "b.json")] } });
  await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("newer"));
});
