/* global document, localStorage */
// Runs before the page is drawn, so that a chosen theme does not appear after a flash of the other one.
try {
  const chosen = localStorage.getItem("theme");
  if (chosen === "light" || chosen === "dark") document.documentElement.dataset.theme = chosen;
} catch {
  // The browser stores nothing for us, so the page follows the system.
}
