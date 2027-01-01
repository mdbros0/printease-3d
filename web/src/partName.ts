/** A part's name as people read it: "soapdish_box_base_lid.stl_2" is "soapdish box base lid 2". Only for showing: the file keeps its own. */
export function partName(name: string): string {
  const shown = name.replace(/\.(stl|3mf|step|stp|obj|amf)(?=_|\s|$)/gi, "").replace(/[_\s]+/g, " ").trim();
  return shown || name;
}
