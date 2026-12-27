// Dark unless the viewer chose light. Remembered on this computer only.
const KEY = "hub-theme";
type Theme = "dark" | "light";

const read = (): Theme => {
  try {
    return localStorage.getItem(KEY) === "light" ? "light" : "dark";
  } catch {
    return "dark"; // storage may be blocked
  }
};

export const theme = (): Theme => (document.documentElement.dataset.theme === "light" ? "light" : "dark");

export function startTheme() {
  document.documentElement.dataset.theme = read();
}

export function toggleTheme(): Theme {
  const next: Theme = theme() === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = next;
  try {
    localStorage.setItem(KEY, next);
  } catch {
    /* it lasts until the page is closed */
  }
  return next;
}
