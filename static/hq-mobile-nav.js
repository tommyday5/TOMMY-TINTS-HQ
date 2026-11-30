"use strict";

(() => {
  const menu = document.querySelector(".hq-mobile-more");
  if (!menu) return;

  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && menu.open) {
      menu.open = false;
      menu.querySelector("summary").focus();
    }
  });
  document.addEventListener("click", event => {
    if (!menu.contains(event.target) || event.target.closest("a")) menu.open = false;
  });
  document.addEventListener("focusin", event => {
    if (!menu.contains(event.target)) menu.open = false;
  });
  window.addEventListener("pageshow", () => { menu.open = false; });
})();
