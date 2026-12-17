// A system notification, only when the window isn't in front (PM-30).
import { api } from "./api.js";

export function notify(title, text) {
  if (typeof document !== "undefined" && document.hasFocus && document.hasFocus()) return;
  api("/api/notify", { method: "POST", body: { title, text } }).catch(() => {});
}
