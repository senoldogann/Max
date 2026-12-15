/* A real child process for the launcher startup integration test. */
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

static volatile sig_atomic_t caught_term;
static volatile sig_atomic_t receipt;

static void on_term(int signal_number) {
  (void)signal_number;
  if (write((int)receipt, "SIGTERM\n", 8) != 8) {
    _Exit(96);
  }
  caught_term = 1;
}

static int home_file(const char *name, int flags) {
  const char *home = getenv("HOME");
  char path[PATH_MAX];
  if (home == NULL || home[0] != '/' ||
      snprintf(path, sizeof path, "%s/%s", home, name) >= (int)sizeof path) {
    _Exit(91);
  }
  int fd = open(path, flags, 0600);
  if (fd < 0) {
    _Exit(92);
  }
  return fd;
}

int main(void) {
  /* No broken test can leave the helper waiting forever. */
  alarm(8);
  sigset_t term;
  sigset_t before;
  sigemptyset(&term);
  sigaddset(&term, SIGTERM);
  if (sigprocmask(SIG_BLOCK, &term, &before) < 0 || sigismember(&before, SIGTERM) != 0) {
    return 3;
  }
  struct sigaction action = {0};
  sigemptyset(&action.sa_mask);
  action.sa_handler = on_term;
  receipt = home_file("engine-receipt", O_WRONLY | O_CREAT | O_EXCL);
  if (sigaction(SIGTERM, &action, NULL) < 0) {
    return 4;
  }
  int pid = home_file("engine-pid", O_WRONLY | O_CREAT | O_EXCL);
  if (dprintf(pid, "%ld\n", (long)getpid()) < 0) {
    return 5;
  }
  close(pid);
  int ready = home_file("engine-ready", O_WRONLY);
  if (write(ready, "1", 1) != 1) {
    return 6;
  }
  close(ready);
  while (!caught_term) {
    sigsuspend(&before);
  }
  close((int)receipt);
  action.sa_handler = SIG_DFL;
  if (sigaction(SIGTERM, &action, NULL) < 0 || raise(SIGTERM) != 0 ||
      sigprocmask(SIG_UNBLOCK, &term, NULL) < 0) {
    return 7;
  }
  return 8;
}
