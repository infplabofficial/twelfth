// Which engine answers the page.
//   "wasm" — the WebAssembly build of relate, in this page (how the hosted demo runs; no server)
//   "http" — the local Python server, `python -m twelfth serve`, which opens data/twelfth.rl read-only
// The local server replaces this file with { backend: "http" } when it serves index.html.
window.TWELFTH_CONFIG = { backend: "wasm" };
