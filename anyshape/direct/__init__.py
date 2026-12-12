"""Direct modeling: shapes built by hand, stored as ops in `anyshape.json` (docs/design.md section 9).

`ops` builds a list of ops into one body, `edit` changes the project data, `code` writes the
equivalent `@part` function. Importing this package never loads the geometry kernel.
"""
