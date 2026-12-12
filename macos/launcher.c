// Contents/MacOS/anyshape: the command line of an app built by tools/bundle.
//
// Runs `python -m anyshape ARGS` with the interpreter inside the app, or `python -m MODULE ARGS` when
// the first argument is -m (how the window starts its process). No PYTHON* variable of the caller gets
// through and neither the current folder nor the user's site-packages is on the module path, so only
// code in the app runs; it writes nothing into the app. Compiled rather than a script: a signature
// on a program lives in the file, on a script in attributes that a plain zip loses.
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

extern char **environ;

int main(int argc, char **argv) {
  char exe[PATH_MAX], real[PATH_MAX], python[PATH_MAX];
  uint32_t size = sizeof exe;
  if (_NSGetExecutablePath(exe, &size) || !realpath(exe, real)) return perror("anyshape"), 127;
  for (int i = 0; i < 2; i++) *strrchr(real, '/') = 0;  // Contents/MacOS/anyshape -> Contents
  if (snprintf(python, sizeof python, "%s/Resources/python/bin/python3.12", real) >= (int)sizeof python)
    return fputs("anyshape: the path of the app is too long\n", stderr), 127;

  for (char **e = environ; *e;) {
    char name[256];
    size_t n = strcspn(*e, "=");
    if (strncmp(*e, "PYTHON", 6) || n >= sizeof name) { e++; continue; }
    memcpy(name, *e, n);
    name[n] = 0;
    unsetenv(name);
    e = environ;
  }
  setenv("PYTHONSAFEPATH", "1", 1);
  setenv("PYTHONNOUSERSITE", "1", 1);
  setenv("PYTHONDONTWRITEBYTECODE", "1", 1);

  int own = argc > 1 && !strcmp(argv[1], "-m");
  char **args = calloc(argc + 3, sizeof *args);
  if (!args) return perror("anyshape"), 127;
  int n = 0;
  args[n++] = python;
  if (!own) { args[n++] = "-m"; args[n++] = "anyshape"; }
  for (int i = 1; i < argc; i++) args[n++] = argv[i];
  execv(python, args);
  return perror(python), 127;
}
