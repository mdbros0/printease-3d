import { partName } from "./partName";

describe("partName", () => {
  it.each([
    ["soapdish_box_base_lid.stl_2", "soapdish box base lid 2"], ["disc_12", "disc 12"], ["Lid.STL", "Lid"], ["hinge pin.step", "hinge pin"],
    ["Body v1.2", "Body v1.2"], ["pin-3.95", "pin-3.95"], ["Rib", "Rib"], ["my__part_", "my part"], ["", ""], [".stl", ".stl"], ["___", "___"],
  ])("%s reads %s", (file, shown) => expect(partName(file)).toBe(shown));
});
