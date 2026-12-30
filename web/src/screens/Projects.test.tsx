import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AddToProject, ProjectList, ProjectPage } from "./Projects";
import { mockApi } from "../testing";

const item = (id: number, name: string, status: string, done_count = 0, copies = 1) =>
  ({ id, model_id: `m${id}`, model_name: name, plate: 1, position: id, copies, done_count, status, added: "x" });
const PROJECT = { id: 7, name: "Chota set", notes: "", created: "x", total: 3, done: 1,
  items: [item(1, "Body", "done", 1), item(2, "Eyes", "printing"), item(3, "Mala", "to_print", 0, 2)] };

describe("ProjectList", () => {
  it("lists projects with progress and creates one", async () => {
    const calls = mockApi({ "GET /api/projects": { body: [{ id: 7, name: "Chota set", notes: "", created: "x", total: 3, done: 1 }] },
      "POST /api/projects": { body: { ...PROJECT, id: 8, name: "New set", items: [], total: 0, done: 0 } } });
    const opened: number[] = [];
    render(<ProjectList onOpen={(id) => opened.push(id)} />);
    expect(await screen.findByText("1/3")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "New project" }));
    await userEvent.type(screen.getByLabelText("Project name"), "New set");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(opened).toEqual([8]));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ name: "New set" });
  });
});

describe("ProjectPage", () => {
  it("shows each item's status and the done count", async () => {
    mockApi({ "GET /api/projects/7": { body: PROJECT } });
    render(<ProjectPage id={7} onBack={() => {}} onOpenModel={() => {}} />);
    expect(await screen.findByText("1 of 3 done")).toBeInTheDocument();
    const rows = screen.getAllByRole("listitem");
    expect(within(rows[0]).getByText("Done 1/1")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Printing")).toBeInTheDocument();
    expect(within(rows[2]).getByText("To print · 0/2")).toBeInTheDocument();
  });

  it("moves, removes and opens items", async () => {
    const calls = mockApi({ "GET /api/projects/7": { body: PROJECT }, "PATCH /api/projects/7/items/3": { body: PROJECT.items[2] },
      "DELETE /api/projects/7/items/2": { body: { ok: true } } });
    const opened: [string, number][] = [];
    render(<ProjectPage id={7} onBack={() => {}} onOpenModel={(m, p) => opened.push([m, p])} />);
    await screen.findByText("Mala");
    await userEvent.click(screen.getByRole("button", { name: "Move Mala up" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ position: 1 }));
    await userEvent.click(screen.getByRole("button", { name: "Remove Eyes" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
    await userEvent.click(screen.getByRole("button", { name: "Open Body" }));
    expect(opened).toEqual([["m1", 1]]);
  });

  it("adds a model's plate to the project", async () => {
    const calls = mockApi({ "GET /api/projects/7": { body: { ...PROJECT, items: [], total: 0, done: 0 } },
      "GET /api/library/models": { body: [{ id: "m9", name: "Rock", status: "ready", info: { plates: [{ index: 1, name: "Plate 1", colours: [] }, { index: 2, name: "Plate 2", colours: [] }] } }] },
      "POST /api/projects/7/items": { body: item(9, "Rock", "to_print") } });
    render(<ProjectPage id={7} onBack={() => {}} onOpenModel={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Add plate" }));
    await userEvent.selectOptions(await screen.findByLabelText("Model"), "m9");
    await userEvent.selectOptions(screen.getByLabelText("Plate"), "2");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ model_id: "m9", plate: 2, copies: 1 }));
  });
});

describe("AddToProject", () => {
  it("adds the plate to a new project", async () => {
    const calls = mockApi({ "GET /api/projects": { body: [] }, "POST /api/projects": { body: { ...PROJECT, id: 5, name: "Set", items: [] } },
      "POST /api/projects/5/items": { body: item(1, "Body", "to_print") } });
    render(<AddToProject modelId="m1" plate={2} plateName="Plate 2" />);
    await userEvent.click(screen.getByRole("button", { name: "Add to project" }));
    await userEvent.type(await screen.findByLabelText("Project name"), "Set");
    expect(screen.getByText("Plate 2")).toHaveClass("truncate");          // the long name sits above, on one line
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText("Added Plate 2 to Set")).toBeInTheDocument();
    expect(calls.find((c) => c.url === "/api/projects/5/items")?.body).toEqual({ model_id: "m1", plate: 2, copies: 1 });
  });
});
