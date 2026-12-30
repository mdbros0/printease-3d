import { api } from "./api";

export type ItemStatus = "to_print" | "printing" | "done";
export interface ProjectItem {
  id: number; model_id: string; model_name: string; plate: number; position: number; copies: number; done_count: number;
  status: ItemStatus; added: string; latest_slice_id?: string | null;
}
export interface ProjectSummary { id: number; name: string; notes: string; created: string; total: number; done: number }
export interface Project extends ProjectSummary { items: ProjectItem[] }

const P = "/api/projects";
export const listProjects = () => api<ProjectSummary[]>(P);
export const getProject = (id: number) => api<Project>(`${P}/${id}`);
export const createProject = (name: string) => api<Project>(P, { method: "POST", json: { name } });
export const updateProject = (id: number, changes: { name?: string; notes?: string }) =>
  api<Project>(`${P}/${id}`, { method: "PATCH", json: changes });
export const deleteProject = (id: number) => api(`${P}/${id}`, { method: "DELETE" });
export const addItem = (id: number, model_id: string, plate: number, copies = 1) =>
  api<ProjectItem>(`${P}/${id}/items`, { method: "POST", json: { model_id, plate, copies } });
export const updateItem = (id: number, item: number, changes: { position?: number; copies?: number }) =>
  api<ProjectItem>(`${P}/${id}/items/${item}`, { method: "PATCH", json: changes });
export const deleteItem = (id: number, item: number) => api(`${P}/${id}/items/${item}`, { method: "DELETE" });

export function statusText(i: ProjectItem): string {
  if (i.status === "printing") return "Printing";
  if (i.status === "done") return `Done ${i.done_count}/${i.copies}`;
  return i.copies > 1 || i.done_count > 0 ? `To print · ${i.done_count}/${i.copies}` : "To print";
}
