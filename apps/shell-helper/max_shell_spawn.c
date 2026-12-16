/*
 * MaxShellHelper: starts one shell command for maxd without MaxAgent's
 * privacy grants (task 321, docs/architecture/hands.md).
 *
 * maxd runs as MaxAgent's child, so macOS holds MaxAgent responsible
 * for it and its Accessibility, Screen Recording, Automation and folder
 * grants cover maxd. A shell command must never inherit those: an
 * injected `osascript` could otherwise click Allow on Max's own
 * approval card. This helper is the one place that disclaims
 * responsibility: it posix_spawns the program maxd names (sandbox-exec,
 * which starts zsh) with responsibility_spawnattrs_setdisclaim, so the
 * child is responsible for itself and starts with no grants.
 *
 * Usage: MaxShellHelper -- <program> [arguments...]
 * The explicit --pty mode requires a fresh session with terminal stdio
 * and only accepts the fixed sandbox executable. It never falls back
 * to ordinary pipe-backed execution.
 * The child's stdin, stdout, stderr, working directory and environment
 * are this process's, which maxd sets. The helper waits, hands the
 * signals it receives on to the child, and ends as the child ended
 * (128 + signal when the child was signalled), so maxd reads the
 * command's own exit status. It runs nothing of its own choosing: the
 * program and its arguments are exactly maxd's.
 */
#include <errno.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

/* Private libSystem API, declared here because no public header names
 * it. It is the documented-in-practice way a launcher disclaims TCC
 * responsibility for a child (the same call terminal emulators and
 * build tools use for the programs they start). */
extern int responsibility_spawnattrs_setdisclaim(posix_spawnattr_t *attrs, int disclaim);

static const int HANDED_ON[] = {SIGTERM, SIGINT, SIGHUP, SIGQUIT, SIGUSR1, SIGUSR2};
static volatile pid_t child = 0;

static void hand_on(int signal_number) {
  if (child > 0) {
    kill(child, signal_number);
  }
}

static bool attach_terminal(void) {
  /* maxd creates a new session and passes the same slave as fd 0/1/2.
   * Inheriting those fds does not itself make the terminal controlling. */
  if (getsid(0) != getpid() || !isatty(STDIN_FILENO)
      || !isatty(STDOUT_FILENO) || !isatty(STDERR_FILENO)) {
    fprintf(stderr, "MaxShellHelper: PTY mode needs a new session and terminal stdio\n");
    return false;
  }
  if (ioctl(STDIN_FILENO, TIOCSCTTY, 0) < 0
      || tcgetpgrp(STDIN_FILENO) != getpgrp()) {
    fprintf(stderr, "MaxShellHelper: cannot attach the controlling terminal\n");
    return false;
  }
  return true;
}

int main(int argc, char **argv) {
  const bool pty = argc > 1 && strcmp(argv[1], "--pty") == 0;
  const int separator = pty ? 2 : 1;
  if (argc <= separator + 1 || strcmp(argv[separator], "--") != 0) {
    fprintf(stderr, "usage: MaxShellHelper [--pty] -- <program> [arguments...]\n");
    return 64;
  }
  char **arguments = &argv[separator + 1];
  if (pty) {
    if (strcmp(arguments[0], "/usr/bin/sandbox-exec") != 0) {
      fprintf(stderr, "MaxShellHelper: PTY mode requires the sandbox executable\n");
      return 64;
    }
    if (!attach_terminal()) {
      return 71;
    }
  }

  /* Signals are blocked before hand_on is installed, so none is caught
   * and dropped while child is still 0; the child starts with this
   * process's original mask and the default actions. maxd kills the
   * whole process group on timeout, which reaches the child directly;
   * handing signals on covers a signal sent to the helper alone. */
  sigset_t handed;
  sigset_t before;
  sigemptyset(&handed);
  for (size_t index = 0; index < sizeof HANDED_ON / sizeof HANDED_ON[0]; index++) {
    sigaddset(&handed, HANDED_ON[index]);
  }
  sigprocmask(SIG_BLOCK, &handed, &before);
  /* The child also starts with SIGPIPE at its default action
   * (review-424): maxd may ignore it, and a command writing into a
   * closed pipe must die of SIGPIPE like any shell command, not
   * inherit the ignore and fail writes it cannot explain. */
  sigset_t defaults = handed;
  sigaddset(&defaults, SIGPIPE);
  struct sigaction action;
  memset(&action, 0, sizeof action);
  action.sa_handler = hand_on;
  sigemptyset(&action.sa_mask);
  for (size_t index = 0; index < sizeof HANDED_ON / sizeof HANDED_ON[0]; index++) {
    sigaction(HANDED_ON[index], &action, NULL);
  }

  posix_spawnattr_t attributes;
  posix_spawnattr_init(&attributes);
  posix_spawnattr_setsigmask(&attributes, &before);
  posix_spawnattr_setsigdefault(&attributes, &defaults);
  short flags = POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF;
#ifdef POSIX_SPAWN_CLOEXEC_DEFAULT
  /* The child gets only stdin, stdout and stderr; no descriptor maxd
   * or this helper holds leaks into the command. The flag closes
   * every descriptor the file actions do not name, the standard
   * three included (review-424), so they are dup'ed onto themselves
   * below to keep them. */
  flags |= POSIX_SPAWN_CLOEXEC_DEFAULT;
#endif
  posix_spawnattr_setflags(&attributes, flags);
  posix_spawn_file_actions_t actions;
  posix_spawn_file_actions_init(&actions);
  for (int descriptor = 0; descriptor <= 2; descriptor++) {
    posix_spawn_file_actions_adddup2(&actions, descriptor, descriptor);
  }
  if (responsibility_spawnattrs_setdisclaim(&attributes, 1) != 0) {
    fprintf(stderr, "MaxShellHelper: cannot disclaim responsibility for %s\n", arguments[0]);
    posix_spawn_file_actions_destroy(&actions);
    posix_spawnattr_destroy(&attributes);
    return 71;
  }
  pid_t started = 0;
  int failed = posix_spawn(&started, arguments[0], &actions, &attributes, arguments, environ);
  posix_spawn_file_actions_destroy(&actions);
  posix_spawnattr_destroy(&attributes);
  if (failed != 0) {
    fprintf(stderr, "MaxShellHelper: cannot start %s: %s\n", arguments[0], strerror(failed));
    return 71;
  }
  child = started;
  sigprocmask(SIG_SETMASK, &before, NULL);

  int status = 0;
  while (waitpid(started, &status, 0) < 0) {
    if (errno != EINTR) {
      fprintf(stderr, "MaxShellHelper: cannot wait for %s: %s\n", arguments[0], strerror(errno));
      return 71;
    }
  }
  if (WIFSIGNALED(status)) {
    return 128 + WTERMSIG(status);
  }
  return WIFEXITED(status) ? WEXITSTATUS(status) : 70;
}
