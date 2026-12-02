// The HTTP transport, apart from client.ts so the types there can change without touching it.
import createClient from "openapi-fetch";

import type { paths } from "./schema";

// Same origin: the session cookie (HttpOnly, SameSite=Strict) rides along automatically.
export const api = createClient<paths>({ baseUrl: "", credentials: "same-origin" });
