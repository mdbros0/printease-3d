import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { CameraShare } from "./CameraShare";
import { mockApi } from "../testing";

afterEach(() => { vi.unstubAllGlobals(); localStorage.clear(); });

const expand = async () => fireEvent.click(await screen.findByRole("button", { name: /Camera is shared/ }));

const URL_ = "https://laptop.example.ts.net:8443/s/abc";
const SHARE = { url: URL_, duration: "1h", expires_at: Date.now() / 1000 + 3600, viewers: 2 };

function stubPhoneShare() {
  const share = vi.fn(async () => {});
  vi.stubGlobal("navigator", { ...navigator, share });
  return share;
}

it("makes a link for the picked time and opens the phone share sheet", async () => {
  const share = stubPhoneShare();
  const calls = mockApi({
    "GET /api/share": { body: { share: null, max_viewers: 5 } },
    "POST /api/share": { body: { share: SHARE, max_viewers: 5 } },
  });
  render(<CameraShare printing={false} />);
  fireEvent.click(await screen.findByRole("button", { name: "Share camera" }));
  expect(screen.getByRole("dialog")).toHaveTextContent("Anyone with the link");
  fireEvent.click(screen.getByRole("button", { name: "1 hour" }));
  await waitFor(() => expect(share).toHaveBeenCalledWith({ title: "3D printer camera", url: URL_ }));
  expect(calls.find((c) => c.method === "POST")?.body).toEqual({ duration: "1h" });
  expect(screen.queryByText(URL_)).not.toBeInTheDocument();   // collapsed until asked for
  await expand();
  expect(screen.getByText(URL_)).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("offers 'until this print ends' only while printing", async () => {
  mockApi({ "GET /api/share": { body: { share: null, max_viewers: 5 } } });
  const { rerender } = render(<CameraShare printing={false} />);
  fireEvent.click(await screen.findByRole("button", { name: "Share camera" }));
  expect(screen.queryByRole("button", { name: "Until this print ends" })).not.toBeInTheDocument();
  rerender(<CameraShare printing />);
  expect(screen.getByRole("button", { name: "Until this print ends" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "24 hours" })).toBeInTheDocument();
});

it("shows the active link with its viewers and stops it", async () => {
  const calls = mockApi({
    "GET /api/share": { body: { share: SHARE, max_viewers: 5 } },
    "DELETE /api/share": { body: { share: null, max_viewers: 5 } },
  });
  render(<CameraShare printing />);
  await expand();
  expect(screen.getByText(URL_)).toBeInTheDocument();
  expect(screen.getByText(/2 of 5 watching/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Stop sharing" }));
  expect(await screen.findByRole("button", { name: "Share camera" })).toBeInTheDocument();
  expect(calls.some((c) => c.method === "DELETE" && c.url === "/api/share")).toBe(true);
});

it("copies the link where there is no share sheet", async () => {
  const writeText = vi.fn(async () => {});
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  mockApi({ "GET /api/share": { body: { share: SHARE, max_viewers: 5 } } });
  render(<CameraShare printing />);
  await expand();
  fireEvent.click(screen.getByRole("button", { name: "Send link" }));
  await waitFor(() => expect(writeText).toHaveBeenCalledWith(URL_));
});

it("says why a link could not be made", async () => {
  mockApi({
    "GET /api/share": { body: { share: null, max_viewers: 5 } },
    "POST /api/share": { status: 409, body: { detail: "nothing is printing" } },
  });
  render(<CameraShare printing />);
  fireEvent.click(await screen.findByRole("button", { name: "Share camera" }));
  fireEvent.click(screen.getByRole("button", { name: "Until this print ends" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("nothing is printing");
});
