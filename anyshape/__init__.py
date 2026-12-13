"""Any Shape: prompt hardware into reality.

`from anyshape import *` gives a design file everything it needs to declare parts, assemblies,
purchased items, real-world objects, joints and requirements. See `anyshape guide`.

The authoring API loads on first use (PEP 562), so a command that never reads a design does not
pay for importing it.
"""
__version__ = "0.8.2"  # the one place it is written; tools/release moves it (docs/distribution.md)


def __getattr__(name: str):
    import importlib
    api = importlib.import_module(__name__ + ".api")  # not `from . import api`: that probes this hook
    if name == "__all__":
        return [*api.__all__, "mate", "__version__"]
    if name == "mate":  # a child's place from faces and holes: at=mate.flush(b, "top", "bottom")
        return importlib.import_module(__name__ + ".core.mates")
    try:
        return getattr(api, name)
    except AttributeError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
