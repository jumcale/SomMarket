import { DEMO_MODE } from "./config";
import { demoApi } from "./demoApi";
import { liveApi } from "./liveApi";

/** Single API surface; demo mode swaps the transport, not the call sites. */
export const api = DEMO_MODE ? demoApi : liveApi;
