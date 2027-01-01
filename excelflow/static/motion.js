// Presentation only; calculations and requests remain in studio.js.
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const finePointer = window.matchMedia("(hover: hover) and (pointer: fine)");

export function initTabGlide() {
  const tabs = document.querySelector(".tabs-inner");
  const indicator = document.getElementById("tab-glider");
  function position() {
    const tab = tabs?.querySelector(".nav-item.active");
    if (!tab || !tab.offsetWidth || !indicator) {
      tabs?.classList.remove("has-glider");
      return;
    }
    indicator.dataset.activePage = tab.dataset.page;
    indicator.style.setProperty("--tab-x", tab.offsetLeft + "px");
    indicator.style.setProperty("--tab-y", tab.offsetTop + "px");
    indicator.style.setProperty("--tab-width", tab.offsetWidth + "px");
    indicator.style.setProperty("--tab-height", tab.offsetHeight + "px");
    tabs.classList.add("has-glider");
  }
  if ("ResizeObserver" in window && tabs) {
    const observer = new ResizeObserver(position);
    observer.observe(tabs);
    for (const tab of tabs.querySelectorAll(".nav-item")) observer.observe(tab);
  } else window.addEventListener("resize", position);
  return position;
}

export function setButtonBusy(button, label, progress = null) {
  if (!button) return;
  if (!button.dataset.idleText) button.dataset.idleText = button.textContent;
  button.textContent = label;
  button.setAttribute("aria-busy", "true");
  button.classList.add("button-busy");
  if (Number.isFinite(progress)) {
    button.classList.add("button-determinate");
    button.style.setProperty("--complete", Math.max(0, Math.min(100, progress)) + "%");
  } else {
    button.classList.remove("button-determinate");
    button.style.removeProperty("--complete");
  }
}

export function clearButtonBusy(button) {
  if (!button?.classList.contains("button-busy")) return;
  button.textContent = button.dataset.idleText;
  delete button.dataset.idleText;
  button.removeAttribute("aria-busy");
  button.classList.remove("button-busy", "button-determinate");
  button.style.removeProperty("--complete");
}

export function pulseCheck(event) {
  const check = event.target.closest('input[type="checkbox"]');
  if (!check || reduceMotion.matches) return;
  check.classList.remove("check-pulse");
  requestAnimationFrame(() => check.classList.add("check-pulse"));
}

export function initUploadMotion(zone, button) {
  const icon = zone.querySelector(".upload-icon");
  let last = null, rest = null;
  function reset() {
    last = null;
    for (const property of ["--magnet-x", "--magnet-y"]) button.style.removeProperty(property);
    icon.style.removeProperty("--tilt");
  }
  zone.addEventListener("pointermove", (event) => {
    if (reduceMotion.matches || !finePointer.matches || event.pointerType !== "mouse") return reset();
    const box = zone.getBoundingClientRect(), buttonBox = button.getBoundingClientRect();
    const dx = event.clientX - (box.left + box.width / 2);
    const dy = event.clientY - (buttonBox.top + buttonBox.height / 2);
    const near = Math.abs(dx) <= buttonBox.width / 2 + 24 && Math.abs(dy) <= buttonBox.height / 2 + 20;
    if (!button.matches(":focus-visible, :active") && !button.classList.contains("button-busy") && near) {
      button.style.setProperty("--magnet-x", Math.max(-3, Math.min(3, dx * .025)) + "px");
      button.style.setProperty("--magnet-y", Math.max(-3, Math.min(3, dy * .06)) + "px");
    } else {
      button.style.removeProperty("--magnet-x");
      button.style.removeProperty("--magnet-y");
    }
    if (last) {
      const velocity = (event.clientX - last.x) / Math.max(16, event.timeStamp - last.t);
      icon.style.setProperty("--tilt", Math.max(-5, Math.min(5, velocity * 3)) + "deg");
    }
    last = { x: event.clientX, t: event.timeStamp };
    clearTimeout(rest);
    rest = setTimeout(() => icon.style.removeProperty("--tilt"), 110);
  });
  zone.addEventListener("pointerleave", reset);
  zone.addEventListener("pointercancel", reset);
  button.addEventListener("focus", reset);
  reduceMotion.addEventListener("change", reset);
}

export function initHoldShortcut(button, mayHold, onClick, onHold) {
  let pointer = null, started = 0, qualified = false;
  function clear() {
    pointer = null;
    button.classList.remove("is-holding");
  }
  button.addEventListener("pointerdown", (event) => {
    qualified = false;
    if (!event.isPrimary || event.button !== 0 || !mayHold()) return;
    pointer = event.pointerId;
    started = performance.now();
    button.classList.add("is-holding");
  });
  button.addEventListener("pointerup", (event) => {
    if (event.pointerId !== pointer) return;
    const rect = button.getBoundingClientRect();
    qualified = mayHold() && performance.now() - started >= 650 &&
      event.clientX >= rect.left && event.clientX <= rect.right &&
      event.clientY >= rect.top && event.clientY <= rect.bottom;
    clear();
  });
  const cancel = () => { qualified = false; clear(); };
  button.addEventListener("pointerleave", () => { if (pointer !== null) cancel(); });
  button.addEventListener("pointercancel", cancel);
  button.addEventListener("lostpointercapture", () => { if (pointer !== null) cancel(); });
  button.addEventListener("blur", cancel);
  button.addEventListener("contextmenu", (event) => { if (pointer !== null) event.preventDefault(); });
  button.addEventListener("click", (event) => {
    const held = event.detail > 0 && qualified;
    qualified = false;
    clear();
    if (held) onHold();
    else onClick();
  });
}
