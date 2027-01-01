import { render, screen } from "@testing-library/react";
import { mockApi } from "../testing";
import { Version } from "./Settings";

it("a test build is told apart from the public version", async () => {
  mockApi({ "GET /api/config": { body: { version: "0.1.8", test_build: "Dec 30, 17:46" } } });
  const { unmount } = render(<Version />);
  expect(await screen.findByText("PrintEase 3D 0.1.8 · test build, Dec 30, 17:46")).toBeInTheDocument();
  unmount();
  mockApi({ "GET /api/config": { body: { version: "0.1.8", test_build: null } } });
  render(<Version />);
  expect(await screen.findByText("PrintEase 3D 0.1.8")).toBeInTheDocument();
});
