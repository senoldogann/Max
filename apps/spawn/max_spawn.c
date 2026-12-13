/*
 * max-spawn: starts one program for Max's shell (task 321) so that macOS
 * holds the program responsible for itself, not MaxAgent.
 *
 *   max-spawn <program> [arguments...]
 *
 * maxd runs under MaxAgent, which holds the owner's Accessibility, Screen
 * Recording, Automation and folder grants. A child maxd starts inherits that
 * responsibility, so a shell command (an injected `osascript -l JavaScript`)
 * could click Allow on Max's own approval card. This helper calls
 * responsibility_spawnattrs_setdisclaim before posix_spawn: the program starts
 * as its own responsible process, with no grants unless the owner gives them
 * to it by name.
 *
 * The helper keeps stdin, stdout and stderr. It leads its own session (maxd
 * starts it in one, and it calls setsid itself when it does not), so the
 * program and everything it starts share that session and process group.
 * Signals the helper receives are handed on, and it ends as the program
 * ended. When the program has ended, and when maxd itself goes away (a crash,
 * a restart), the helper clears its session: SIGTERM to every other process
 * in it, up to a second's grace, then SIGKILL. A child the program left in
 * the background (`cmd &`, nohup, a changed process group) therefore never
 * outlives the run or the engine. A child that calls setsid itself leaves the
 * session and is out of reach; only a command the owner approved can.
 *
 * Exit codes of its own: 64 (EX_USAGE) without a program, 71 (EX_OSERR) when
 * the spawn or the wait fails.
 */
#include <errno.h>
#include <libproc.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/event.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

/* Private in libSystem (macOS 10.14 and later); Chromium and WebKit call it
 * the same way. */
extern int responsibility_spawnattrs_setdisclaim(posix_spawnattr_t *attrs, int disclaim);

static const int HANDED_ON[] = {SIGTERM, SIGINT, SIGHUP, SIGQUIT, SIGUSR1, SIGUSR2};
static volatile pid_t child = 0;

static void hand_on(int signal_number) {
  if (child > 0) {
    kill(child, signal_number);
  }
}

/* A kqueue that fires when the program or maxd (the parent) exits. */
static int watch_exits(pid_t program, pid_t parent) {
  int queue = kqueue();
  if (queue < 0) {
    return -1;
  }
  struct kevent changes[2];
  EV_SET(&changes[0], program, EVFILT_PROC, EV_ADD | EV_ONESHOT, NOTE_EXIT, 0, NULL);
  EV_SET(&changes[1], parent, EVFILT_PROC, EV_ADD | EV_ONESHOT, NOTE_EXIT, 0, NULL);
  if (kevent(queue, changes, 2, NULL, 0, NULL) < 0) {
    close(queue);
    return -1;
  }
  return queue;
}

/* Sends signal_number to every process in this helper's session but the
 * helper; returns how many it found, or -1 when the list cannot be read. */
static int signal_session(int signal_number) {
  pid_t self = getpid();
  pid_t session = getsid(0);
  int bytes = proc_listpids(PROC_ALL_PIDS, 0, NULL, 0);
  if (bytes <= 0) {
    return -1;
  }
  size_t capacity = (size_t)bytes + 256 * sizeof(pid_t);
  pid_t *pids = malloc(capacity);
  if (pids == NULL) {
    return -1;
  }
  bytes = proc_listpids(PROC_ALL_PIDS, 0, pids, (int)capacity);
  int found = 0;
  for (int index = 0; index < bytes / (int)sizeof(pid_t); index++) {
    pid_t pid = pids[index];
    if (pid > 0 && pid != self && getsid(pid) == session) {
      kill(pid, signal_number);
      found++;
    }
  }
  free(pids);
  return found;
}

/* SIGTERM to the rest of the session, up to a second's grace, then SIGKILL. */
static void clear_session(void) {
  if (signal_session(SIGTERM) != 0) {
    for (int tick = 0; tick < 20 && signal_session(0) != 0; tick++) {
      usleep(50000);
    }
  }
  signal_session(SIGKILL);
}

/* Waits until the program exits; clears the session first if maxd exits. */
static void wait_for_exit(pid_t program, pid_t parent) {
  if (getppid() != parent) {
    clear_session();
    return;
  }
  int queue = watch_exits(program, parent);
  if (queue < 0) {
    /* maxd may have gone between the check above and the registration. */
    if (getppid() != parent) {
      clear_session();
    }
    return;
  }
  for (;;) {
    struct kevent event;
    int count = kevent(queue, NULL, 0, &event, 1, NULL);
    if (count < 0 && errno == EINTR) {
      continue;
    }
    if (count == 1 && (pid_t)event.ident == parent) {
      clear_session();
    }
    break;
  }
  close(queue);
}

int main(int argc, char *argv[]) {
  if (argc < 2) {
    fprintf(stderr, "max-spawn: usage: max-spawn <program> [arguments...]\n");
    return 64;
  }
  pid_t parent = getppid();
  /* Fails with EPERM when maxd already made the helper a session leader. */
  setsid();
  sigset_t handed;
  sigset_t before;
  sigemptyset(&handed);
  struct sigaction action;
  memset(&action, 0, sizeof action);
  action.sa_handler = hand_on;
  sigemptyset(&action.sa_mask);
  for (size_t index = 0; index < sizeof HANDED_ON / sizeof HANDED_ON[0]; index++) {
    sigaddset(&handed, HANDED_ON[index]);
    sigaction(HANDED_ON[index], &action, NULL);
  }
  sigprocmask(SIG_BLOCK, &handed, &before);
  posix_spawnattr_t attributes;
  posix_spawnattr_init(&attributes);
  posix_spawnattr_setsigmask(&attributes, &before);
  posix_spawnattr_setsigdefault(&attributes, &handed);
  posix_spawnattr_setflags(&attributes, POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF);
  int disclaimed = responsibility_spawnattrs_setdisclaim(&attributes, 1);
  if (disclaimed != 0) {
    fprintf(stderr, "max-spawn: cannot disclaim responsibility: %s\n", strerror(disclaimed));
    posix_spawnattr_destroy(&attributes);
    return 71;
  }
  pid_t started = 0;
  int failed = posix_spawn(&started, argv[1], NULL, &attributes, &argv[1], environ);
  posix_spawnattr_destroy(&attributes);
  if (failed != 0) {
    fprintf(stderr, "max-spawn: cannot start %s: %s\n", argv[1], strerror(failed));
    return 71;
  }
  child = started;
  sigprocmask(SIG_SETMASK, &before, NULL);
  wait_for_exit(started, parent);
  int status = 0;
  while (waitpid(started, &status, 0) < 0) {
    if (errno != EINTR) {
      fprintf(stderr, "max-spawn: cannot wait for %s: %s\n", argv[1], strerror(errno));
      return 71;
    }
  }
  clear_session();
  if (WIFSIGNALED(status)) {
    signal(WTERMSIG(status), SIG_DFL);
    raise(WTERMSIG(status));
  }
  return WIFEXITED(status) ? WEXITSTATUS(status) : 70;
}
