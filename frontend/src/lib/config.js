export const DEMO_MODE = process.env.REACT_APP_DEMO_MODE === "true";
export const API_BASE = `${(process.env.REACT_APP_BACKEND_URL || "").replace(/\/$/, "")}/api`;
// Static snapshot location; PUBLIC_URL is "." for relative GitHub Pages builds.
export const DEMO_BASE = `${process.env.PUBLIC_URL || ""}/demo`;
