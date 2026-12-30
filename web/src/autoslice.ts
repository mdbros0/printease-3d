/** Me > Slicing: slice quietly in the background when a model's setup screen opens (per device, off by default). */
const KEY = "printhub.autoslice";
export const autoSliceOn = () => localStorage.getItem(KEY) === "1";
export const setAutoSlice = (on: boolean) => localStorage.setItem(KEY, on ? "1" : "0");
