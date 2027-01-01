import { render, screen, waitFor } from "@testing-library/react";
import { Suspense } from "react";
import { lazyScreen } from "./lazyScreen";

afterEach(() => { vi.restoreAllMocks(); sessionStorage.clear(); });
const show = (S: React.ComponentType) => render(<Suspense fallback={<p>wait</p>}><S /></Suspense>);

it("shows the screen once its file is there", async () => {
  show(lazyScreen(async () => () => <p>Library</p>, vi.fn()));
  expect(screen.getByText("wait")).toBeInTheDocument();
  expect(await screen.findByText("Library")).toBeInTheDocument();
});

it("after an update the old file is gone: reload once, then say so instead of reloading for ever", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const reload = vi.fn();
  const gone = () => Promise.reject(new Error("404"));
  const { unmount } = show(lazyScreen(gone, reload));
  await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
  unmount();
  show(lazyScreen(gone, reload));
  expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  expect(reload).toHaveBeenCalledTimes(1);
});
