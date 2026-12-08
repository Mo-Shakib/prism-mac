// Web links: opened in the user's browser (a new tab in the browser preview).

import { inTauri } from "./api";
import { IS_MAC } from "./platform";

/** Prism on GitHub. */
export const REPO_URL = "https://github.com/FortoGraphy/prism-download-manager";
/** macOS builds are maintained and signed by this fork. */
export const UPDATE_REPO_URL = IS_MAC ? "https://github.com/Mo-Shakib/prism-mac" : REPO_URL;

export async function openUrl(url: string) {
  if (inTauri) {
    const opener = await import("@tauri-apps/plugin-opener");
    await opener.openUrl(url);
  } else {
    window.open(url, "_blank", "noopener");
  }
}
