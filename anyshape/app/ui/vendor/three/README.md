three.js 0.187.0, MIT (LICENSE beside this file).

Source: https://registry.npmjs.org/three/-/three-0.187.0.tgz
Integrity: sha512-Qiu7R+Cmh8CstZsY1uJOSWnVlfo7ZtNLV7mF8Jltk3LB3AtDu9cRZlcnRKkAk8Y4z6KKw35z7Y7Urd7jWY8etA==
(read 2026-12-12; matches the registry's `dist.integrity`).

Files: `build/three.core.js`, `build/three.module.js`, and `examples/jsm/controls/{Orbit,Transform}Controls.js`.
The one change: in the two controls, `from 'three'` reads `from '../three.module.js'`, so the
window needs no import map. To upgrade, replace the files from a newer tarball and repeat that edit.
