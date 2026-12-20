// Adds a language link (EN <-> FR) to the menu bar. Every language is a sibling
// directory of the build output (book/en, book/fr, ...), see scripts/docs/build.sh.
(function () {
  const LANGS = { en: "English", fr: "Français" };
  const here = document.documentElement.lang || "en";
  // `path_to_root` is defined by mdBook: relative path from this page to the book root.
  const root = new URL(path_to_root || "./", window.location.href);
  const page = window.location.pathname.slice(root.pathname.length);
  const bar = document.querySelector(".right-buttons");
  if (!bar) return;
  for (const [code, label] of Object.entries(LANGS)) {
    if (code === here) continue;
    const a = document.createElement("a");
    a.className = "icon-button";
    a.title = label;
    a.setAttribute("aria-label", label);
    a.textContent = code.toUpperCase();
    a.style.cssText = "font-weight:600;font-size:1.4rem;line-height:1;";
    a.href = new URL(`../${code}/${page}`, root).href + window.location.hash;
    bar.prepend(a);
  }
})();
