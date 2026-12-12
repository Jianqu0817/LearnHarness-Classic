# Inochi2D browser runtime

`inochi2d.js` and `inochi2d_bg.wasm` are unmodified prebuilt
wasm-bindgen / Inox2D (WebGL2) files from [AITuber OnAir's React Inochi2D example][upstream],
pinned to commit `93beae9229527f2b90ba71342cb8d4639a7d8abb`. They are served
by LearnHarness Classic from the local installation. The upstream example
controller, secondary-motion module, and Aka model are not included.

The browser adapter in `web/src/theme/Inochi2DAvatarEngine.tsx` uses the
runtime's buffer loader, parameter setters, camera, and frame tick directly.
It applies the upstream WebGL `CLAMP_TO_BORDER` → `CLAMP_TO_EDGE` substitution
only to this character canvas rather than changing the WebGL prototype.

See [AITUBER-ONAIR-LICENSE.txt](AITUBER-ONAIR-LICENSE.txt) and
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) for licensing, including
Inox2D (BSD 2-Clause) and the Rust dependencies.

[upstream]: https://github.com/shinshin86/aituber-onair/tree/93beae9229527f2b90ba71342cb8d4639a7d8abb/packages/core/examples/react-inochi2d-app/public/inochi2d/runtime
