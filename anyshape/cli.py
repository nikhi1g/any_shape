"""The `anyshape` command: global flags, the verb table, and where a verb runs.

    anyshape [-C DIR] [--json] [--no-daemon] VERB ...

Each verb is `anyshape/commands/<verb>.py` with `HELP = "one line"` and `run(argv, ctx) -> int`,
imported only when called, so one broken module costs one verb. Help is read from the source
without importing it. With a project, a verb runs in the project's application process (kernel
warm); without one, or with `--no-daemon` or ANYSHAPE_NO_DAEMON=1, it runs here.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

COMMANDS = Path(__file__).parent / "commands"

# verb -> arguments, as in docs/design.md sections 5, 9 and 10
VERBS = {
    "guide": "[--short | look|change|check|make|person]",
    "new": "NAME [--from TEMPLATE] [--prompt TEXT] [--budget USD] [--gap TEXT] | --list",
    "project": "[budget=USD] [gap=TEXT] [root=REF] [name=N] [settings.SECTION.KEY=VALUE] ... (- clears) | agents",
    "build": "",
    "tree": "[PATH] [--depth N]",
    "show": "PATH",
    "set": "PATH.PARAM=VALUE ...",
    "unset": "PATH.PARAM ...",
    "swap": "PATH DEFINITION|--clear",
    "pose": "JOINT_PATH=VALUE ...|--reset [JOINT_PATH ...] [--preview]",
    "measure": "[A] [B] [--face N | --edge N | --section z=MM | --features]",
    "check": "[--only NAME,...] [--all] [--list] [--explain CODE]",
    "render": "[PATH] [--view sheet|turntable|iso|front|back|top|bottom|right|left|AZ/EL] [--size WxH] "
              "[--section x=10|x|-x] [--explode K] [--highlight P] [--hide P] [--labels|--label P] "
              "[--thumbs [--children]] [--light] [--out DIR]",
    "export": "[PATH ...] [--step --iges --brep --stl --3mf --gltf --dxf --all] [--face N] [--out DIR] "
              "[--force] [--refs] [--config NAME | --configs] [--files] [--nest WxH [--gap G]]",
    "draw": "[PATH|--all] [--sheet A3] [--section] [--detail [VIEW:]X,Y,R[,SCALE]] [--pdf --svg --dxf]",
    "bom": "[PATH] [--csv] [--links] [--cut]",
    "source": "find QUERY [--all] [--kind K] | add KEY --supplier S --price X [--pn P --url U --date D --pack N "
              "--kind listing|estimate --ships DAYS --note T --params k=v,... --breaks PACKS:USD,... --stock MM] | "
              "list [KEY|--missing] | rm KEY ... [--supplier S --pn P]",
    "make": "[PATH] [--no-files] [--links] [--hobby|--service] [--units N] [--package]",
    "print": "[PATH] [--no-slice]",
    "sim": "list | joints | edge | sweep [JOINT ...] [--steps N] | reach TIP[:PORT] [--samples N] | "
           "ik TIP[:PORT] X,Y,Z | motors [--factor F] [--slope DEG] | settle|drive|run [--seconds S] "
           "[--slope DEG] [--heading DEG] | drive [--decel MM_S2] | run [--edge MM] [--drop MM] | "
           "drop [--height MM] [--tilt DEG --axis X,Y,Z] | urdf|mjcf [--out DIR] | tipping [PATH,...] "
           "[--slope DEG] [--dir DEG] [--force N|fx,fy,fz] [--at x,y,z] [--empty] [--support PATH,...] | "
           "fea PATH --fixed SEL --load LOAD [--mesh MM] [--material KEY] [--png] [--converge] | "
           "fea PATH --modes N [--fixed SEL]",
    "calc": "NAME k=v ... | --list",
    "lib": "[QUERY] [--list] [--kind parts|refs|features|materials|processes]",
    "shape": "new NAME [--material M --process P --color C] | list | show NAME | ops | code NAME | cp NAME NEW | "
             "rm NAME | add NAME OP k=v ... [--at INDEX] [--infer] | edit NAME ID k=v ... | del NAME ID | "
             "mv NAME ID INDEX | set NAME k=v ... | port NAME PORT pos=x,y,z [rot=..] | port NAME PORT --clear | "
             "face NAME [N] | sketch NAME ID [add WORDS|set N VALUE|del N|infer] | refine NAME [--apply]",
    "add": "PARENT NAME USE [pos=x,y,z rot=rx,ry,rz k=v ...]",
    "remove": "PATH",
    "import": "FILE [name=NAME] [to=PARENT|none] [pos=x,y,z] [rot=rx,ry,rz] [material=M] [frame=file]",
    "duplicate": "PATH [pos=x,y,z]",
    "drop": "PATH ...",
    "mirror": "PATH ... x|y|z",
    "group": "PATH PATH ... [name=NAME]",
    "ungroup": "PATH",
    "lock": "PATH ...",
    "unlock": "PATH ...",
    "align": "PATH PATH ... [x=min|mid|max] [y=min|mid|max] [z=min|mid|max] [to=PATH]",
    "place": "PATH pos=x,y,z [rot=rx,ry,rz] | PATH flush=FACE,OTHER:FACE [offset=MM] [flip=true] | "
             "PATH concentric=HOLE,OTHER:HOLE [offset=MM] [flip=true] | PATH --clear",
    "config": "save|load|rm NAME | list",
    "diff": "A [B]",
    "undo": "[--peek | --list [N]]",
    "redo": "[--peek | --list [N]]",
    "wire": "list|check [--all]|diagram|pins|firmware|kicad|harness [--csv]|board [PATH ...] [--gerber] "
            "[--kicad] [--save NAME | --on BOARD]",
    "note": "add TEXT [--path P --face N --at x,y,z] [--by human|agent] | list [--all] | resolve ID [--by human|agent]",
    "report": "[--open] [--no-make] [--no-pdf] [--out DIR]",
    "spec": "[PATH] [--all] [--no-pdf] [--no-make] [--no-checks]",
    "assemble": "[PATH] [--no-pictures]",
    "open": "[--sheet] [--url]",
    "status": "",
    "stop": "",
    "doctor": "",
    "view": "focus PATH | select [PATH ...] | hide|show|isolate PATH ... | section x=10|off|--clear | explode K | "
            "camera iso|top|top-front-right|persp|ortho|... | zoom in|out|K | fit [PATH ...] | "
            "glass [PATH ...] | shot [FILE]",
    "selection": "",
    "batch": "[--keep-going] [--one-step] < steps.txt",
}
LOCAL = {"guide", "new", "stop", "open", "doctor"}  # run here; `open` starts the process itself
ATTACH = {"status", "view", "selection"}  # use a running process, never start one
USAGE = "usage: anyshape [-C DIR] [--json] [--no-daemon] [--watch] VERB ... | --completion zsh|bash"
FLAGS = ["-C", "--json", "--no-daemon", "--watch", "--completion", "--help", "--version"]


class Opts:
    def __init__(self) -> None:
        self.dir: str | None = None
        self.json = False
        self.no_daemon = False
        self.help = False
        self.version = False
        self.watch = False
        self.completion: str | None = None


def parse(argv: list[str]) -> tuple[Opts, str | None, list[str]]:
    """Split the global flags from `VERB ARGS...`. Raises ValueError on a bad flag."""
    o, i = Opts(), 0
    while i < len(argv):
        a = argv[i]
        if a == "-C" or a.startswith("-C") and len(a) > 2:
            if a == "-C":
                if i + 1 >= len(argv):
                    raise ValueError("-C needs a directory")
                i += 1
                a = "-C" + argv[i]
            o.dir = os.path.expanduser(a[2:])
        elif a.startswith("--project="):
            o.dir = os.path.expanduser(a.split("=", 1)[1])
        elif a == "--json":
            o.json = True
        elif a == "--no-daemon":
            o.no_daemon = True
        elif a in ("-h", "--help", "help"):
            o.help = True
        elif a == "--version":
            o.version = True
        elif a == "--watch":
            o.watch = True
        elif a == "--completion":
            if i + 1 >= len(argv):
                raise ValueError("--completion needs a shell: zsh or bash")
            i += 1
            o.completion = argv[i]
        elif a.startswith("-"):
            import difflib
            near = difflib.get_close_matches(a, FLAGS, n=1)
            raise ValueError(f"unknown flag {a}" + (f"; did you mean {near[0]}?" if near else ""))
        else:
            rest = argv[i + 1:]
            end = rest.index("--") if "--" in rest else len(rest)
            if "--json" in rest[:end]:  # no verb has its own --json: after the verb it still means this
                o.json = True
                rest = [x for k, x in enumerate(rest) if k >= end or x != "--json"]
            return o, a, rest
        i += 1
    return o, None, []


def doc(verb: str) -> tuple[str | None, str | None]:
    """(HELP, module docstring) of a verb, read from its source without importing it."""
    import ast
    try:
        tree = ast.parse((COMMANDS / f"{verb}.py").read_bytes())
    except (OSError, SyntaxError, ValueError):
        return None, None
    help_ = None
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == "HELP" for t in targets):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                help_ = node.value.value
    return help_, ast.get_docstring(tree)


def help_rows(ctx) -> None:
    """Every verb with its one line, kernel never loaded."""
    if not ctx.json:
        ctx.text(USAGE)
    width = max(map(len, VERBS))
    for verb, args in VERBS.items():
        h, _ = doc(verb)
        if ctx.json:
            ctx.row("verb", name=verb, args=args or None, help=h, built=h is not None)
        else:
            ctx.text(f"  {verb:<{width}}  {h or '(not built yet)'}")
    if not ctx.json:
        ctx.text("anyshape VERB --help for its arguments; anyshape guide for how to work")


def asks_help(rest: list[str]) -> bool:
    """-h or --help anywhere before a bare `--`: `view shot --help` asks for help, it names no file."""
    head = rest[: rest.index("--")] if "--" in rest else rest
    return "-h" in head or "--help" in head


def verb_help(verb: str, ctx) -> int:
    h, d = doc(verb)
    if ctx.json:
        ctx.row("verb", name=verb, args=VERBS[verb] or None, help=h, doc=d)
        return 0
    ctx.text(f"usage: anyshape {verb} {VERBS[verb]}".rstrip())
    if h:
        ctx.text(h)
    if d and d.strip() != (h or "").strip():
        ctx.text(d)
    return 0


def unknown(verb: str, ctx) -> int:
    import difflib
    near = difflib.get_close_matches(verb, list(VERBS), n=3, cutoff=0.5)
    return ctx.fail("usage", f"unknown verb {verb!r}",
                    hint=f"did you mean {' or '.join(near)}?" if near else "anyshape --help lists the verbs",
                    status=2)


def parser(prog: str):
    """An argparse parser whose errors raise ValueError instead of printing and exiting, and whose
    options take negative numbers and coordinates (`--at -1,2,3`) as their values."""
    import argparse
    import re
    negative = re.compile(r"-\.?\d[\d.eE+-]*(,-?\.?\d[\d.eE+-]*)*")

    class Parser(argparse.ArgumentParser):
        def error(self, message):
            raise ValueError(f"{prog}: {message}")

        def parse_known_args(self, args=None, namespace=None):
            args, glued, i = list(sys.argv[1:] if args is None else args), [], 0
            while i < len(args):
                act = self._option_string_actions.get(args[i])
                if act is not None and act.nargs != 0 and i + 1 < len(args) and negative.fullmatch(args[i + 1]):
                    glued.append(f"{args[i]}={args[i + 1]}")  # argparse alone reads -1,2,3 as an option
                    i += 2
                    continue
                glued.append(args[i])
                i += 1
            return super().parse_known_args(glued, namespace)

    return Parser(prog=f"anyshape {prog}", add_help=False)


def run_verb(verb: str, argv: list[str], ctx) -> int:
    """Import one verb and run it in this process. Every failure becomes an exit code and a row."""
    import importlib

    from .project import ProjectError
    try:
        mod = importlib.import_module(f"anyshape.commands.{verb}")
    except ModuleNotFoundError as e:
        if e.name in (f"anyshape.commands.{verb}", "anyshape.commands"):
            return ctx.fail("verb.missing", f"{verb} is not built yet", hint="anyshape --help lists what is")
        return ctx.fail("verb.broken", f"{verb}: {e}", hint="that module is missing; tell its owner")
    except Exception as e:
        return ctx.fail("verb.broken", f"{verb}: {type(e).__name__}: {e}{_where(e)}", hint="tell its owner")
    try:
        ctx.argv = [verb, *argv]  # what a save records as the command behind its undo step
        return int(mod.run(list(argv), ctx) or 0)
    except SystemExit as e:  # argparse inside a verb: usage error (2) or its own --help (0)
        return e.code if isinstance(e.code, int) else (0 if e.code is None else 2)
    except ProjectError as e:
        return project_failure(ctx, e)
    except KeyError as e:
        msg = e.args[0] if e.args and isinstance(e.args[0], str) else repr(e)
        return ctx.fail("not_found", msg, hint="anyshape tree lists the paths")
    except ValueError as e:
        return ctx.fail("value", f"{e}{_where(e)}")
    except Exception as e:
        return ctx.fail("crash", f"{verb}: {type(e).__name__}: {e}{_where(e)}", hint="a bug; tell the owner of the verb")


def project_file(ctx) -> Path | None:
    """The project file a command would use, found as `Project.find` finds it, without reading it."""
    from .project import FILE
    start = Path(getattr(ctx, "_project_dir", None) or os.environ.get("ANYSHAPE_PROJECT") or os.getcwd())
    start = start.expanduser().resolve()
    return next((d / FILE for d in (start, *start.parents) if (d / FILE).is_file()), None)


def project_failure(ctx, e: Exception) -> int:
    """Why a command has no project, with the next step: make one, or repair the one that is there."""
    return ctx.fail(getattr(e, "code", "project.none"), str(e), hint=getattr(e, "hint", "") or "")


def _where(e: BaseException) -> str:
    import traceback
    tb = traceback.extract_tb(e.__traceback__)
    if not tb:
        return ""
    f = tb[-1]
    return f" at {Path(f.filename).name}:{f.lineno}"


def dispatch(argv: list[str], ctx) -> int:
    """Global flags, help, unknown verbs, then the verb, all in this process with `ctx`."""
    try:
        o, verb, rest = parse(argv)
    except ValueError as e:
        return ctx.fail("usage", str(e), hint=USAGE, status=2)
    if o.json:
        ctx.json = True
    if o.version:
        from .app import commit, release
        ctx.row("anyshape", version=release(), commit=commit())
        return 0
    if verb is None:
        help_rows(ctx)
        return 0 if o.help else 2
    if verb not in VERBS:
        return unknown(verb, ctx)
    if o.help or asks_help(rest):
        return verb_help(verb, ctx)
    return run_verb(verb, rest, ctx)


ZSH = """#compdef anyshape
_anyshape() {
  local -a verbs
  verbs=(@ITEMS@)
  local i=2
  while (( i < CURRENT )); do
    case ${words[i]} in
      -C|--completion) (( i += 2 )) ;;
      -*) (( i += 1 )) ;;
      *) break ;;
    esac
  done
  if [[ ${words[CURRENT-1]} == -C ]]; then
    _files -/
  elif (( i >= CURRENT )); then
    _describe -t verbs 'anyshape verb' verbs
  else
    _files
  fi
}
if (( $+functions[compdef] )); then compdef _anyshape anyshape; fi
"""
BASH = """_anyshape() {
  local cur=${COMP_WORDS[COMP_CWORD]} prev=${COMP_WORDS[COMP_CWORD-1]} i=1
  while [ "$i" -lt "$COMP_CWORD" ]; do
    case ${COMP_WORDS[i]} in
      -C|--completion) i=$((i + 2)) ;;
      -*) i=$((i + 1)) ;;
      *) break ;;
    esac
  done
  if [ "$prev" = "-C" ]; then
    COMPREPLY=($(compgen -d -- "$cur"))
  elif [ "$i" -ge "$COMP_CWORD" ]; then
    COMPREPLY=($(compgen -W "@VERBS@" -- "$cur"))
  else
    COMPREPLY=($(compgen -f -- "$cur"))
  fi
}
complete -o default -F _anyshape anyshape
"""


def completion(shell: str) -> str | None:
    """A completion script for the verbs: `eval "$(anyshape --completion zsh)"`."""
    if shell == "bash":
        return BASH.replace("@VERBS@", " ".join(VERBS))
    if shell == "zsh":
        def item(v: str) -> str:
            h = (doc(v)[0] or "").replace(":", " ").replace("'", "").replace("\\", "")
            return f"'{v}:{h}'"
        return ZSH.replace("@ITEMS@", " ".join(item(v) for v in VERBS))
    return None


def watch(argv: list[str], o: Opts, runs: int | None = None, interval: float = 0.5) -> int:
    """Run the command, then again each time the project file or a design source changes."""
    from .project import Project, ProjectError
    inner = [a for a in argv if a != "--watch"]
    try:
        project = Project.find(o.dir)
    except ProjectError:
        return main(inner)
    n, code, seen = 0, 0, None
    while runs is None or n < runs:
        stamp = project.stamp()
        if stamp != seen:
            # The stamp from before the run: an edit made while it runs is seen next time. A verb that
            # saves runs once more and then settles, since saving the same opinion writes nothing.
            seen = stamp
            n += 1
            print(f"watch run={n} at={time.strftime('%H:%M:%S')}", flush=True)
            code = main(inner)
            sys.stdout.flush()
            continue
        time.sleep(interval)
    return code


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        try:
            o, verb, rest = parse(argv)
        except ValueError:
            o, verb, rest = None, None, []
        if o and o.completion:
            script = completion(o.completion)
            if script is None:
                from .context import Ctx
                return Ctx().fail("usage", f"no completion for {o.completion!r}", hint="zsh or bash", status=2)
            sys.stdout.write(script)
            return 0
        if o and o.watch and verb:
            return watch(argv, o)
        if verb == "batch" and "--" not in rest and not o.help and not asks_help(rest):
            if sys.stdin is None or sys.stdin.isatty():
                from .context import Ctx
                return Ctx().fail("usage", "batch reads commands from stdin", hint="anyshape batch < steps.txt",
                                  status=2)
            lines = sys.stdin.read().splitlines()
            argv = argv[: len(argv) - len(rest)] + rest + ["--", *lines]
            rest = rest + ["--", *lines]
        if (o and verb in VERBS and not o.help and not asks_help(rest) and verb not in LOCAL
                and not (o.no_daemon or os.environ.get("ANYSHAPE_NO_DAEMON"))):
            from .app import call
            r = call([*(["--json"] if o.json else []), verb, *rest], o.dir, start=verb not in ATTACH)
            if r is not None:
                if r.get("out"):
                    sys.stdout.write(r["out"])
                    sys.stdout.flush()
                if r.get("err"):
                    sys.stderr.write(r["err"])
                return int(r.get("code", 1))
        from .context import Ctx
        return dispatch(argv, Ctx(project_dir=o.dir if o else None))
    except BrokenPipeError:  # `anyshape tree | head`
        try:
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass
        return 0
    except KeyboardInterrupt:
        return 130
