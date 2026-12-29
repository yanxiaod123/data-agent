import { createContext, useContext } from "react";
import type { Client } from "../shared/api/client";
import type { Principal, Project, Workspace } from "../shared/api/types";
export const Session = createContext<null | {
  api: Client;
  me: Principal;
  projects: Project[];
  disconnect: () => void;
  refresh: () => void;
}>(null);
export const ProjectState = createContext<null | {
  id: string;
  workspace: Workspace;
  lastConversation?: string;
  rememberConversation: (id: string) => void;
  refresh: () => void;
}>(null);
export function useSession() {
  return useContext(Session)!;
}
export function useProject() {
  return useContext(ProjectState)!;
}
