import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { TickBox } from "./ui";

function Row() {
  const [on, setOn] = useState(false);
  return <label><TickBox checked={on} onChange={setOn} />Plate 1</label>;
}

it("is a real checkbox that its label and the keyboard can tick", async () => {
  render(<Row />);
  const box = screen.getByRole("checkbox", { name: "Plate 1" });
  await userEvent.click(screen.getByText("Plate 1"));
  expect(box).toBeChecked();
  box.focus();
  await userEvent.keyboard(" ");
  expect(box).not.toBeChecked();
});
