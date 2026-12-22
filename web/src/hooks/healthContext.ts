import { createContext, useContext } from "react";
import type { HealthState } from "./useHealth";

export const HealthContext = createContext<HealthState>({ kind: "loading" });
export const useHealthState = () => useContext(HealthContext);
