// Reveal a selected tab inside its scrollable row without moving the page.
export function revealTab(tab) {
  const row = tab.parentElement;
  if (row.scrollWidth <= row.clientWidth) return;
  const bounds = row.getBoundingClientRect();
  const item = tab.getBoundingClientRect();
  if (item.left < bounds.left) row.scrollLeft += item.left - bounds.left - 4;
  else if (item.right > bounds.right) row.scrollLeft += item.right - bounds.right + 4;
}
