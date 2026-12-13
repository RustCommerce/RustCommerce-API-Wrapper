// Makes each part of the sidebar (a "# Title" in SUMMARY.md) foldable. All parts
// start open; the reader's choice is remembered, and the part holding the current
// page is always shown. Parts are identified by their position, which is the same
// in every language.
//
// Shared with the Python client docs: edit it in the rustcommerce repository,
// then copy it by hand to the other repository.
(function () {
  // One key per published site, shared by its languages (the parent of the book).
  const KEY = "docs-folded-parts:" + new URL(`${path_to_root || "./"}../`, window.location.href).pathname;
  // Lucide "chevron-down".
  const CHEVRON =
    '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>';

  let folded;
  try {
    folded = new Set(JSON.parse(localStorage.getItem(KEY)) || []);
  } catch {
    folded = new Set();
  }

  function save() {
    try {
      localStorage.setItem(KEY, JSON.stringify([...folded]));
    } catch {
      // Storage refused (private mode): folding still works for this page.
    }
  }

  // mdBook marks the current page and heading with a class only: say it to
  // assistive technology too. The heading changes while scrolling.
  const sidebar = document.querySelector("#mdbook-sidebar");
  function markCurrent() {
    sidebar.querySelectorAll("a[aria-current]").forEach((a) => a.removeAttribute("aria-current"));
    sidebar.querySelector("a.active")?.setAttribute("aria-current", "page");
    sidebar.querySelector("a.current-header")?.setAttribute("aria-current", "location");
  }
  if (sidebar) {
    new MutationObserver(markCurrent).observe(sidebar, {
      subtree: true,
      childList: true,
      attributeFilter: ["class"],
    });
    markCurrent();
  }

  const titles = document.querySelectorAll("#mdbook-sidebar .chapter > li.part-title");
  titles.forEach((title, index) => {
    const items = [];
    for (let li = title.nextElementSibling; li; li = li.nextElementSibling) {
      if (li.classList.contains("part-title")) break;
      items.push(li);
    }

    const button = document.createElement("button");
    button.type = "button";
    button.className = "part-toggle";

    const label = document.createElement("span");
    label.className = "part-label";
    label.textContent = title.textContent.trim();
    button.append(label);
    button.insertAdjacentHTML("beforeend", CHEVRON);
    title.replaceChildren(button);

    const show = (open) => {
      button.setAttribute("aria-expanded", String(open));
      items.forEach((li) => li.classList.toggle("part-folded", !open));
    };
    const current = items.some((li) => li.querySelector("a.active"));
    show(current || !folded.has(index));

    button.addEventListener("click", () => {
      const open = button.getAttribute("aria-expanded") !== "true";
      if (open) folded.delete(index);
      else folded.add(index);
      save();
      show(open);
    });
  });
})();
