import { api } from "./api";

export interface Task { id: number; name: string; interval_h: number; since_h: number; due: boolean; done_on: string; builtin: boolean }
export interface MaintenanceData { hours: number; tasks: Task[] }

export const getMaintenance = () => api<MaintenanceData>("/api/maintenance");
export const markDone = (id: number) => api<Task>(`/api/maintenance/${id}/done`, { method: "POST" });
export const addTask = (name: string, interval_h: number) => api<Task>("/api/maintenance", { method: "POST", json: { name, interval_h } });
export const editTask = (id: number, name: string, interval_h: number) =>
  api<Task>(`/api/maintenance/${id}`, { method: "PATCH", json: { name, interval_h } });
export const deleteTask = (id: number) => api(`/api/maintenance/${id}`, { method: "DELETE" });
