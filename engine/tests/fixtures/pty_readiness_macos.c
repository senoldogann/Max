/* Test-only Darwin spawn fixture. No program, command, or child arguments are supplied externally. */
#define _DARWIN_C_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

static int record_once(const char *path) {
  const int file = open(path, O_WRONLY | O_CREAT | O_EXCL, 0600);
  if (file < 0) {
    return 71;
  }
  const bool complete = write(file, "ran\n", 4) == 4;
  const int closed = close(file);
  return complete && closed == 0 ? 0 : 71;
}

static pid_t wait_for(pid_t child, int *status, int flags) {
  pid_t finished;
  do {
    finished = waitpid(child, status, flags);
  } while (finished < 0 && errno == EINTR);
  return finished;
}

static bool permitted(int deadline_ms) {
  struct pollfd release = {.fd = STDIN_FILENO, .events = POLLIN};
  char one = 0;
  /* Error, closed pipe, bad input and deadline all mean no release. */
  return poll(&release, 1, deadline_ms) == 1 && (release.revents & POLLIN) != 0
         && read(STDIN_FILENO, &one, 1) == 1 && one == 'G';
}

int main(int argc, char **argv) {
  if (argc == 3 && strcmp(argv[1], "--child") == 0) {
    return record_once(argv[2]);
  }
  const bool deadline_fixture = argc == 3 && strcmp(argv[2], "--deadline-fixture") == 0;
  if (argc != 2 && !deadline_fixture) {
    return 64;
  }

  posix_spawnattr_t attr;
  if (posix_spawnattr_init(&attr) != 0) {
    return 71;
  }
  if (posix_spawnattr_setflags(&attr, POSIX_SPAWN_START_SUSPENDED) != 0) {
    posix_spawnattr_destroy(&attr);
    return 71;
  }
  pid_t child = 0;
  char *fixed[] = {argv[0], "--child", argv[1], NULL};
  const int started = posix_spawn(&child, fixed[0], NULL, &attr, fixed, environ);
  posix_spawnattr_destroy(&attr);
  if (started != 0) {
    return 71;
  }
  int status = 0;
  if (wait_for(child, &status, WUNTRACED) != child || !WIFSTOPPED(status)) {
    return 71;
  }

  const int deadline_ms = deadline_fixture ? 100 : 30000;
  const bool granted = puts("ready") >= 0 && fflush(stdout) == 0 && permitted(deadline_ms);
  /* This process owns the unreaped child. No external PID is accepted. */
  if (kill(child, granted ? SIGCONT : SIGKILL) < 0 && errno != ESRCH) {
    return 71;
  }
  if (wait_for(child, &status, 0) != child) {
    return 71;
  }
  if (granted) {
    return WIFEXITED(status) ? WEXITSTATUS(status) : 71;
  }
  return WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL ? 77 : 71;
}
