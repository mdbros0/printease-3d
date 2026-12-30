/** Calls shared by the first-run page and Me > Printer connection. */
import { api } from "./api";

export interface Tools { orca: boolean; profiles: boolean; running: boolean; step: string; progress: number; error: string }
export interface SetupState { needed: boolean; tools: Tools; printer_host: string; printer_ok: boolean }
export interface PrinterInfo { name: string; model: string }

export const toolsReady = (t: Tools) => t.orca && t.profiles;
export const post = <T,>(path: string, json: unknown = {}) => api<T>(path, { method: "POST", json });
export const message = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");
