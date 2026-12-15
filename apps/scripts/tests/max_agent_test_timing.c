/* A test-only timing shim. It never replaces spawn/wait/kill or forwards
 * a signal: it injects SIGTERM into its own throwaway launcher process.
 * The engine receives a clean environment and never loads this shim. */
#include <dlfcn.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static bool injected;

static bool timing_is(const char *expected) {
  const char *mode = getenv("MAX_SIGNAL_TEST_PHASE");
  return mode != NULL && strcmp(mode, expected) == 0;
}

static int scratch_file(const char *name, int flags) {
  const char *home = getenv("MAX_SIGNAL_TEST_HOME");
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

static void witness(const char *note) {
  int fd = scratch_file("timing", O_WRONLY | O_CREAT | O_APPEND);
  size_t size = strlen(note);
  if (write(fd, note, size) != (ssize_t)size) {
    _Exit(93);
  }
  close(fd);
}

static void wait_for_engine_handler(void) {
  int fd = scratch_file("engine-ready", O_RDONLY | O_NONBLOCK);
  struct pollfd watch = {.fd = fd, .events = POLLIN};
  char ready = 0;
  if (poll(&watch, 1, 5000) != 1 || read(fd, &ready, 1) != 1 || ready != '1') {
    _Exit(94);
  }
  close(fd);
  witness("engine-ready\n");
}

#ifdef __APPLE__
/* dyld does not interpose the interposer's own call to the original. */
#define SHIM_MASK fixture_sigprocmask
#define SHIM_ACTION fixture_sigaction
#define ACTUAL_MASK sigprocmask
#define ACTUAL_ACTION sigaction
#else
#define SHIM_MASK sigprocmask
#define SHIM_ACTION sigaction
typedef int (*mask_function)(int, const sigset_t *, sigset_t *);
typedef int (*action_function)(int, const struct sigaction *, struct sigaction *);
static int actual_mask(int how, const sigset_t *set, sigset_t *old) {
  mask_function call = (mask_function)dlsym(RTLD_NEXT, "sigprocmask");
  return call != NULL ? call(how, set, old) : -1;
}
static int actual_action(int sig, const struct sigaction *action, struct sigaction *old) {
  action_function call = (action_function)dlsym(RTLD_NEXT, "sigaction");
  return call != NULL ? call(sig, action, old) : -1;
}
#define ACTUAL_MASK actual_mask
#define ACTUAL_ACTION actual_action
#endif

int SHIM_MASK(int how, const sigset_t *set, sigset_t *old) {
  if (timing_is("before") && !injected && how == SIG_BLOCK && set != NULL &&
      sigismember(set, SIGTERM) == 1 && sigismember(set, SIGUSR1) == 1) {
    injected = true;
    witness("before-block\n");
    if (raise(SIGTERM) != 0) {
      _Exit(95);
    }
  } else if (timing_is("after") && injected && how == SIG_SETMASK && set != NULL &&
             sigismember(set, SIGTERM) == 0) {
    /* The real posix_spawn has now returned. Let the test engine install
     * its handler before the already pending SIGTERM is forwarded. */
    wait_for_engine_handler();
    injected = false;
  }
  return ACTUAL_MASK(how, set, old);
}

int SHIM_ACTION(int sig, const struct sigaction *action, struct sigaction *old) {
  int result = ACTUAL_ACTION(sig, action, old);
  if (timing_is("after") && !injected && result == 0 && sig == SIGTERM &&
      action != NULL && action->sa_handler != SIG_DFL && action->sa_handler != SIG_IGN) {
    injected = true;
    witness("handler-installed\n");
    if (raise(SIGTERM) != 0) {
      _Exit(95);
    }
  }
  return result;
}

#ifdef __APPLE__
#define INTERPOSE(replacement, original)                                        \
  __attribute__((used)) static const struct {                                   \
    const void *new_function;                                                    \
    const void *old_function;                                                    \
  } interpose_##original __attribute__((section("__DATA,__interpose"))) = {       \
      (const void *)&replacement, (const void *)&original}
INTERPOSE(fixture_sigprocmask, sigprocmask);
INTERPOSE(fixture_sigaction, sigaction);
#endif
