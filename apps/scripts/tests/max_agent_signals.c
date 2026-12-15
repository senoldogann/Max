/* Tasks 484/485: drive the launcher's real signal mask and handler, but
 * replace account lookup, spawn, child waits and inter-process signalling.
 * The only signal raised goes to this test process; no other PID is used. */
#include <errno.h>
#include <pwd.h>
#include <signal.h>
#include <spawn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>

static struct passwd *fixture_account(uid_t uid);
static int fixture_dyld(char *path, uint32_t *length);
static int fixture_spawn(pid_t *pid, const char *path,
                         const posix_spawn_file_actions_t *actions,
                         const posix_spawnattr_t *attributes,
                         char *const arguments[], char *const environment[]);
int fixture_waitid(idtype_t kind, id_t pid, siginfo_t *info, int flags);
static pid_t fixture_waitpid(pid_t pid, int *status, int flags);
static int fixture_forward(pid_t pid, int signal_number);

#define getpwuid fixture_account
#define _NSGetExecutablePath fixture_dyld
#define posix_spawn fixture_spawn
#define waitid fixture_waitid
#define waitpid fixture_waitpid
#define kill fixture_forward
#define main launcher_entry
#include "../../agent/max_agent.c"
#undef main
#undef kill
#undef waitpid
#undef waitid
#undef posix_spawn
#undef _NSGetExecutablePath
#undef getpwuid

enum { FIXTURE_PID = 123, FIXTURE_STATUS = 42 };
static const char *fixture_home;
static const char *test_case;
static bool exit_observed;
static bool observation_interrupted;
static bool reap_interrupted;
static volatile sig_atomic_t forwards;
static volatile sig_atomic_t last_signal;

static void check(bool matches, const char *description) {
  if (!matches) {
    fprintf(stderr, "%s: %s\n", test_case, description);
    exit(1);
  }
}

static struct passwd *fixture_account(uid_t uid) {
  (void)uid;
  static struct passwd account;
  account.pw_name = "launcher-fixture";
  account.pw_dir = (char *)fixture_home;
  return &account;
}

static int fixture_dyld(char *path, uint32_t *length) {
  (void)path;
  (void)length;
  return -1;
}

static bool signal_is_blocked(int signal_number) {
  sigset_t mask;
  check(sigprocmask(SIG_SETMASK, NULL, &mask) == 0, "could not read signal mask");
  return sigismember(&mask, signal_number) == 1;
}

static void check_mask(bool blocked) {
  for (size_t i = 0; i < sizeof HANDED_ON / sizeof HANDED_ON[0]; i++) {
    check(signal_is_blocked(HANDED_ON[i]) == blocked, "forwarded signal mask is wrong");
  }
}

static int fixture_spawn(pid_t *pid, const char *path,
                         const posix_spawn_file_actions_t *actions,
                         const posix_spawnattr_t *attributes,
                         char *const arguments[], char *const environment[]) {
  (void)path;
  (void)actions;
  (void)arguments;
  (void)environment;
  check_mask(true);
  if (strcmp(test_case, "inherited") == 0) {
    struct sigaction signal_action;
    check(sigaction(SIGCHLD, NULL, &signal_action) == 0, "could not read SIGCHLD");
    check(signal_action.sa_handler == SIG_DFL, "inherited SIGCHLD would auto-reap the child");
  }
  sigset_t child_mask;
  sigset_t child_defaults;
  check(posix_spawnattr_getsigmask(attributes, &child_mask) == 0, "no child mask");
  check(posix_spawnattr_getsigdefault(attributes, &child_defaults) == 0, "no child defaults");
  check(sigismember(&child_mask, SIGUSR1) == 0, "child would inherit the startup block");
  check(sigismember(&child_defaults, SIGUSR1) == 1, "child would not restore the default");
  check(raise(SIGUSR1) == 0, "could not queue the startup signal");
  check(forwards == 0, "startup signal ran before the child was assigned");
  *pid = FIXTURE_PID;
  return 0;
}

int fixture_waitid(idtype_t kind, id_t pid, siginfo_t *info, int flags) {
  check(kind == P_PID && pid == FIXTURE_PID, "wait must observe the owned child");
  check((flags & (WEXITED | WNOWAIT)) == (WEXITED | WNOWAIT), "observation released the PID");
  if (strcmp(test_case, "signal") == 0) {
    check(signal_is_blocked(SIGTERM), "did not preserve the inherited signal mask");
  } else {
    check_mask(false);
  }
  if (strcmp(test_case, "reap") == 0 && !observation_interrupted) {
    observation_interrupted = true;
    errno = EINTR;
    return -1;
  }
  info->si_pid = FIXTURE_PID;
  exit_observed = true;
  return 0;
}

static pid_t fixture_waitpid(pid_t pid, int *status, int flags) {
  (void)flags;
  check(pid == FIXTURE_PID, "wait must reap the owned child");
  check(forwards == 1 && last_signal == SIGUSR1, "startup signal was not forwarded once");
  if (strcmp(test_case, "reap") == 0) {
    /* Verify the safety precondition before simulating a reap. Do not send
     * an inter-process signal or try to make the OS reuse a PID. */
    check(exit_observed, "reap was attempted without retaining ownership through observation");
    check_mask(true);
    check(child == 0, "forwarding was not disarmed before the reap");
    if (!reap_interrupted) {
      reap_interrupted = true;
      errno = EINTR;
      return -1;
    }
    check(raise(SIGUSR2) == 0, "could not queue the late signal");
    check(forwards == 1, "late signal entered the forwarding handler");
  }
  *status = strcmp(test_case, "signal") == 0 ? SIGTERM : FIXTURE_STATUS << 8;
  return FIXTURE_PID;
}

static int fixture_forward(pid_t pid, int signal_number) {
  if (pid != FIXTURE_PID) {
    _Exit(2);
  }
  forwards++;
  last_signal = signal_number;
  errno = ESRCH;
  return -1;
}

int main(int argc, char **argv) {
  if (argc != 3) {
    return 2;
  }
  test_case = argv[1];
  fixture_home = argv[2];
  if (strcmp(test_case, "errno") == 0) {
    child = FIXTURE_PID;
    errno = EAGAIN;
    hand_on(SIGUSR1);
    check(errno == EAGAIN, "handler changed the interrupted code's errno");
    check(forwards == 1, "handler did not attempt the fixture signal");
    return 0;
  }
  if (strcmp(test_case, "inherited") == 0) {
    check(signal(SIGCHLD, SIG_IGN) != SIG_ERR, "could not set the fixture disposition");
  }
  sigset_t mask;
  sigemptyset(&mask);
  if (strcmp(test_case, "signal") == 0) {
    sigaddset(&mask, SIGTERM);
  }
  check(sigprocmask(SIG_SETMASK, &mask, NULL) == 0, "could not set the fixture mask");
  check(launcher_entry() == FIXTURE_STATUS, "launcher did not mirror the engine exit code");
  check(forwards == 1, "launcher unexpectedly forwarded another signal");
  return 0;
}
