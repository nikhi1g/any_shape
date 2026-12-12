# Licence texts the app's packages do not ship themselves

Read from each project's own repository on 2026-12-12, at its current state (Open CASCADE: tag V8_0_1). Every
other package carries its text in `Contents/Resources/python/lib/python3.12/site-packages/NAME.dist-info/`;
`licences.md` beside this file in the app lists them all.

The kernel package `cadquery-ocp-novtk` 8.0.1.1.0 (Apache-2.0) holds these libraries, unmodified, in
`site-packages/OCP/.dylibs/`:

| Library | Licence taken | Source |
|---|---|---|
| Open CASCADE Technology (`libTK*`) | LGPL-2.1 with the Open CASCADE exception | https://github.com/Open-Cascade-SAS/OCCT/tree/V8_0_1 |
| LibRaw | CDDL-1.0 | https://github.com/LibRaw/LibRaw |
| FreeImage | FreeImage Public License | https://freeimage.sourceforge.io |
| FreeType | FreeType License | https://freetype.org |
| the rest | permissive, the files here | each file names its project |

To run the app with an Open CASCADE of your own, replace the libraries in that folder, then sign them and the app
again: `codesign --force --sign - LIBRARY...` and `codesign --force --sign - AnyShape.app`. The interpreter is signed
so that it loads libraries of any signer.
