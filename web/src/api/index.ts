import type { Api } from "./client";
import { httpApi } from "./client";

// `VITE_MOCK=1` swaps the backend for in-memory fixtures. The mock is a separate chunk, never loaded in production.
export const api: Api =
  import.meta.env.VITE_MOCK === "1" ? (await import("../mocks/mockApi")).mockApi : httpApi;

export { ApiError, LOCKED_EVENT, isMissingEndpoint } from "./client";
export type { Api } from "./client";
