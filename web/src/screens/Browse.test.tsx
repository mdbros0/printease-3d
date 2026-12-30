import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Browse } from "./Browse";
import { BrowseDetail } from "./BrowseDetail";
import { mockApi } from "../testing";

const ITEM = { source: "printables", id: "5", name: "Frog", author: "ann", thumbnail: null, downloads: 9 };
const DETAIL = { ...ITEM, description: "hop", likes: 3, published: "2026-12-01", images: [], url: "https://www.printables.com/model/5",
  files: [{ id: "11", type: "stl", name: "frog.3mf", size: 2_500_000 }] };

describe("Browse", () => {
  it("shows popular models first and searches as you type", async () => {
    const calls = mockApi({ "GET /api/browse/printables/search": { body: { items: [ITEM], page: 1 } } });
    const onOpen = vi.fn();
    render(<Browse onOpen={onOpen} />);
    expect(await screen.findByText("Frog")).toBeInTheDocument();
    expect(screen.getByText("Popular on Printables")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Search models"), "frog");
    await waitFor(() => expect(calls.some((c) => c.url.includes("q=frog"))).toBe(true));
    await userEvent.click(await screen.findByRole("button", { name: "Open Frog" }));
    expect(onOpen).toHaveBeenCalledWith("printables", "5");
  });

  it("comes back to the same search and results after opening a model page", async () => {
    const calls = mockApi({ "GET /api/browse/printables/search": { body: { items: [ITEM], page: 1 } } });
    const first = render(<Browse onOpen={() => {}} />);
    await userEvent.type(screen.getByLabelText("Search models"), "frog");
    await userEvent.click(await screen.findByRole("button", { name: "Open Frog" }));
    const searches = calls.filter((c) => c.url.includes("/search")).length;
    first.unmount();
    render(<Browse onOpen={() => {}} />);
    expect(screen.getByLabelText("Search models")).toHaveValue("frog");
    expect(await screen.findByText("Frog")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 600));
    expect(calls.filter((c) => c.url.includes("/search")).length).toBe(searches);   // nothing was searched again
  });

  it("sorts, filters by category and 'printed by others', and says so in the request", async () => {
    const calls = mockApi({
      "GET /api/browse/sources": { body: [{ id: "printables", name: "Printables", makes_filter: true,
        sorts: [{ id: "", name: "Best" }, { id: "latest", name: "Newest" }, { id: "rating", name: "Top rated" }] }] },
      "GET /api/browse/printables/categories": { body: [{ id: "7", name: "Toys" }] },
      "GET /api/browse/printables/search": { body: { items: [ITEM], page: 1 } } });
    render(<Browse onOpen={() => {}} />);
    await screen.findByText("Frog");
    await userEvent.click(await screen.findByRole("button", { name: "Top rated" }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("sort=rating"))).toBe(true));
    expect(screen.getByText("Top rated on Printables")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /With community prints/ }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("makes=true"))).toBe(true));
    await userEvent.selectOptions(await screen.findByLabelText("Category"), "7");
    await waitFor(() => expect(calls.some((c) => c.url.includes("category=7"))).toBe(true));
  });

  it("saves a model with the heart and lists it under Saved, even offline", async () => {
    localStorage.clear();
    mockApi({ "GET /api/browse/printables/search": { body: { items: [ITEM], page: 1 } } });
    render(<Browse onOpen={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Save Frog" }));
    expect(screen.getByRole("button", { name: "Unsave Frog" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: /^Saved/ }));
    expect(screen.getByText("Saved models")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open Frog" })).toBeInTheDocument();
    localStorage.clear();
  });

  it("shows the server's message when the site is unreachable", async () => {
    mockApi({ "GET /api/browse/printables/search": { status: 502, body: { detail: "Printables is not reachable" } } });
    render(<Browse onOpen={() => {}} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Printables is not reachable");
  });
});

describe("BrowseDetail", () => {
  it("adds a file to the library and opens the model", async () => {
    mockApi({ "GET /api/browse/printables/models/5": { body: DETAIL },
      "POST /api/browse/printables/import": { body: { model: { id: "m9" }, duplicate: false } } });
    const onImported = vi.fn();
    render(<BrowseDetail source="printables" id="5" onBack={() => {}} onImported={onImported} />);
    expect(await screen.findByText(/2.5 MB/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add frog.3mf to library" }));
    await waitFor(() => expect(onImported).toHaveBeenCalledWith("m9"));
  });

  it("puts the 3MF first, adds every file of a multi-part model in one go, and offers to look for a 3MF elsewhere", async () => {
    const multi = { ...DETAIL, files: [{ id: "1", type: "stl", name: "body.stl", size: 1 }, { id: "2", type: "stl", name: "lid.stl", size: 1 },
      { id: "3", type: "stl", name: "pin.stl", size: 1 }] };
    const calls = mockApi({ "GET /api/browse/printables/models/5": { body: multi },
      "GET /api/browse/sources": { body: [{ id: "printables", name: "Printables" }, { id: "makerworld", name: "MakerWorld" }] },
      "GET /api/browse/makerworld/search": { body: { items: [{ source: "makerworld", id: "9", name: "Frog box", author: "bo" }], page: 1 } },
      "POST /api/browse/printables/import": { body: { model: { id: "m" }, duplicate: false } } });
    const many = vi.fn(), open = vi.fn();
    render(<BrowseDetail source="printables" id="5" onBack={() => {}} onImported={() => {}} onImportedMany={many} onOpenModel={open} />);
    await userEvent.click(await screen.findByRole("button", { name: "Look for it on other sites" }));
    await userEvent.click(await screen.findByRole("button", { name: /Frog box/ }));
    expect(open).toHaveBeenCalledWith("makerworld", "9");
    await userEvent.click(screen.getByRole("button", { name: "Add all 3 files" }));
    await waitFor(() => expect(many).toHaveBeenCalledWith(["m", "m", "m"]));
    expect(calls.filter((c) => c.url.endsWith("/import")).map((c) => c.body.file_id)).toEqual(["1", "2", "3"]);
  });

  it("groups files by folder with an Add folder button, and falls back to picking the downloaded file when the site wants a human check", async () => {
    const withFolders = { ...DETAIL, files: [{ id: "1", type: "stl", name: "loose.stl", size: 1 },
      { id: "2", type: "stl", name: "hook-a.stl", size: 1, folder: "Hooks" }, { id: "3", type: "stl", name: "hook-b.stl", size: 1, folder: "Hooks" }] };
    const calls = mockApi({ "GET /api/browse/printables/models/5": { body: withFolders },
      "POST /api/browse/printables/import": { status: 502, body: { detail: "Printables now asks for a human check before each download" } },
      "POST /api/library/upload": { body: { model: { id: "m" }, duplicate: false } } });
    render(<BrowseDetail source="printables" id="5" onBack={() => {}} onImported={() => {}} />);
    expect(await screen.findByText("Hooks")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add all 2 files in Hooks" }));
    await waitFor(() => expect(screen.getByRole("region", { name: "Download by hand" })).toBeInTheDocument());
    expect(calls.filter((c) => c.url.endsWith("/import"))).toHaveLength(1);   // stops after the first refusal
    await userEvent.upload(screen.getByLabelText("Choose downloaded files"), new File(["x"], "hooks.zip"));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/library/upload")).toBe(true));
  });

  it("shows the rich details: stats, designer's print, description, file notes and designer's G-code", async () => {
    const rich = { ...DETAIL, author_avatar: null, rating: { avg: 4.8, count: 167 }, makes: 213, views: 900, license: "CC0", category: "Toys", tags: ["frog"],
      designer_print: { hours: 3.88, grams: 58, nozzles: [0.4], materials: ["PLA"], printer: "MK3" },
      blocks: [{ type: "h", level: 2, text: [{ text: "Printing tips" }] }, { type: "list", ordered: false, items: [{ depth: 0, text: [{ text: "use ", }, { text: "10% infill", b: 1 }] }] }],
      files: [{ id: "11", type: "stl", name: "frog.3mf", size: 2_500_000, note: "rounded edges, harder to print", created: "2026-11-30", preview: null }],
      other_files: [{ id: "12", type: "stl", name: "frog.step", size: 100, note: "" }],
      sliced_files: [{ id: "7", name: "frog.gcode", size: 5, note: "", hours: 1.5, grams: 20, layer: 0.2, nozzle: 0.4, material: "PLA", printer: "MK3" }],
      pdf: "https://media.printables.com/x.pdf" };
    mockApi({ "GET /api/browse/printables/models/5": { body: rich } });
    render(<BrowseDetail source="printables" id="5" onBack={() => {}} onImported={() => {}} />);
    expect(await screen.findByText("Printing tips")).toBeInTheDocument();
    expect(screen.getByText("10% infill")).toBeInTheDocument();
    expect(screen.getByTitle("Rating")).toHaveTextContent("4.8 (167)");
    expect(screen.getByRole("region", { name: "Designer's print" })).toHaveTextContent("3h 53m");
    expect(screen.getByText("rounded edges, harder to print")).toBeInTheDocument();
    expect(screen.getByText(/1 other file/)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Designer's print files" })).toHaveTextContent("frog.gcode");
    expect(screen.getByRole("link", { name: /Instructions/ })).toHaveAttribute("href", "https://media.printables.com/x.pdf");
    expect(screen.getByLabelText("Tags")).toHaveTextContent("frog");
  });

  it("keeps Open on the site at the top, links a remix to its original, and saves from the top bar", async () => {
    localStorage.clear();
    mockApi({ "GET /api/browse/printables/models/5": { body: { ...DETAIL, source_name: "Printables", remix_of: [{ id: "99", name: "Original frog", url: null }] } } });
    const onOpenModel = vi.fn();
    render(<BrowseDetail source="printables" id="5" onBack={() => {}} onImported={() => {}} onOpenModel={onOpenModel} />);
    const open = await screen.findByRole("link", { name: /Open on Printables/ });
    const section = screen.getByRole("region", { name: "Model on Printables" });
    expect(section.firstElementChild).toContainElement(open);   // in the top bar, not at the bottom
    await userEvent.click(screen.getByRole("button", { name: "Original frog" }));
    expect(onOpenModel).toHaveBeenCalledWith("printables", "99");
    await userEvent.click(screen.getByRole("button", { name: "Save this model" }));
    expect(screen.getByRole("button", { name: "Remove from saved" })).toBeInTheDocument();
    localStorage.clear();
  });

  it("explains when a model has no importable file", async () => {
    mockApi({ "GET /api/browse/printables/models/5": { body: { ...DETAIL, files: [] } } });
    render(<BrowseDetail source="printables" id="5" onBack={() => {}} onImported={() => {}} />);
    expect(await screen.findByText(/no .3mf or .stl file/)).toBeInTheDocument();
  });
});

describe("BrowseDetail comments", () => {
  it("shows comments with their replies and loads more", async () => {
    const calls = mockApi({ "GET /api/browse/printables/models/5/comments": () => ({ body: { comments: [{ id: "1", author: "ann", avatar: null, created: "2026-12-01", text: "Nice print", images: [],
        replies: [{ id: "2", author: "bo", avatar: null, created: "2026-12-02", text: "Agreed", images: [] }] }], next_offset: 20 } }),
      "GET /api/browse/printables/models/5": { body: { ...DETAIL, files: [] } } });
    render(<BrowseDetail source="printables" id="5" onBack={() => {}} onImported={() => {}} />);
    expect(await screen.findByText("Nice print")).toBeInTheDocument();
    expect(screen.getByText("Agreed")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "More comments" }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("offset=20"))).toBe(true));
  });
});

describe("Browse: All tab", () => {
  it("mixes every site, names each card's site, and survives one site failing", async () => {
    localStorage.removeItem("browse-source");
    mockApi({
      "GET /api/browse/sources": { body: [{ id: "printables", name: "Printables" }, { id: "makerworld", name: "MakerWorld" }, { id: "thingiverse", name: "Thingiverse" }] },
      "GET /api/browse/printables/search": { body: { items: [{ source: "printables", id: "1", name: "P one" }, { source: "printables", id: "2", name: "P two" }], page: 1 } },
      "GET /api/browse/makerworld/search": { body: { items: [{ source: "makerworld", id: "9", name: "M one" }], page: 1 } },
      "GET /api/browse/thingiverse/token": { status: 502, body: { detail: "no token" } } });
    render(<Browse onOpen={() => {}} />);
    expect(await screen.findByText("M one")).toBeInTheDocument();
    expect(screen.getByText("Popular everywhere")).toBeInTheDocument();
    const names = screen.getAllByRole("button", { name: /^Open / }).map((b) => b.getAttribute("aria-label"));
    expect(names).toEqual(["Open P one", "Open M one", "Open P two"]);          // one from each in turn
    expect(screen.getAllByText("Printables").length).toBeGreaterThan(1);       // the tab plus the badges
    expect(screen.getByText(/Thingiverse: no token/)).toBeInTheDocument();
  });
});
