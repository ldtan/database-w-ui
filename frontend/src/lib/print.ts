/** Printing one part of the page, and nothing else.
 *
 *  The app's print views — QR codes, barcode labels — share one mechanism, defined by
 *  the print stylesheet in `index.css`: a view stamps `qr-printing` on `<html>`, its
 *  printable subtree is copied into `#qr-print-root` (a direct child of `<body>`),
 *  and everything else is hidden by `display`. Kept here, once, because the reasons
 *  it is built this way are easy to undo by accident in a second copy:
 *
 *  - **A copy, moved to the top level, hidden around by `display`.** The tidier
 *    version — leave the sheet where it is, `visibility: hidden` on the app and
 *    `visible` on the subtree — was tried and is broken: `visibility` is the one
 *    property a descendant can turn back on, so it is also the one a component
 *    library can. PrimeReact sets it on `.p-button-label`, and every button's text
 *    printed straight through its hidden parent. `display: none` cannot be undone
 *    from inside, but it takes the whole subtree with it — so the content has to be
 *    a *sibling* of what is hidden rather than nested in a dialog that is itself
 *    hidden. Hence the copy.
 *  - **A clone rather than a move**: the originals stay mounted and React keeps
 *    owning them, and there is nothing interactive to lose — the codes are `<img>`
 *    tags with data: URLs and captions, which survive `cloneNode` intact, inline
 *    custom properties (`--qr-size`, `--barcode-width`) included.
 *  - **`afterprint`, with a timeout behind it**: the class must come off even in a
 *    browser that never fires the event, or the app stays blank.
 *
 *  The names say "qr" for history only: they predate the second print view. */
const PRINTING = "qr-printing";
const ROOT_ID = "qr-print-root";

export function printNode(source: HTMLElement): void {
  const host = document.createElement("div");
  host.id = ROOT_ID;
  host.appendChild(source.cloneNode(true));
  document.body.appendChild(host);
  document.documentElement.classList.add(PRINTING);

  const clear = () => {
    document.documentElement.classList.remove(PRINTING);
    host.remove();
  };
  window.addEventListener("afterprint", clear, { once: true });
  window.setTimeout(clear, 60_000);
  window.print();
}
