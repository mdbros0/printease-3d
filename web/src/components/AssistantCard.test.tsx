import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi } from "../testing";
import { AssistantCard } from "./AssistantCard";

const command = "C:\\Users\\Sam Lee\\PrintEase 3D\\python\\python.exe";

describe("AssistantCard", () => {
  it("copies a command PowerShell keeps whole, and settings with an escaped path", async () => {
    mockApi({ "GET /api/assistant": { body: { command, args: ["-m", "orcaslicer_mcp"] } } });
    const user = userEvent.setup();
    render(<AssistantCard />);
    await user.click(await screen.findByRole("button", { name: "Copy for Claude Code" }));
    expect(await navigator.clipboard.readText()).toBe(`claude mcp add --scope user printease "--" "${command}" -m orcaslicer_mcp`);
    await user.click(screen.getByRole("button", { name: "Copy for Claude Desktop" }));
    expect(JSON.parse(await navigator.clipboard.readText()).mcpServers.printease).toEqual({ command, args: ["-m", "orcaslicer_mcp"] });
  });

  it("shows the text when the browser won't copy", async () => {
    mockApi({ "GET /api/assistant": { body: { command, args: ["-m", "orcaslicer_mcp"] } } });
    const user = userEvent.setup();
    vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("no"));
    render(<AssistantCard />);
    await user.click(await screen.findByRole("button", { name: "Copy for Claude Code" }));
    expect((await screen.findByRole("textbox", { name: "Copy this" }) as HTMLTextAreaElement).value).toContain("claude mcp add");
  });

  it("offers nothing to copy outside the installed app", async () => {
    mockApi({ "GET /api/assistant": { body: { command: null, args: [] } } });
    render(<AssistantCard />);
    expect(await screen.findByText(/installed Windows app/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("copies the CC2 skill", async () => {
    mockApi({ "GET /api/assistant": { body: { command, args: [], skill: "---\nname: cc2-printing" } } });
    const user = userEvent.setup();
    render(<AssistantCard />);
    await user.click(await screen.findByRole("button", { name: "Copy the CC2 skill" }));
    expect(await navigator.clipboard.readText()).toContain("name: cc2-printing");
  });
});
