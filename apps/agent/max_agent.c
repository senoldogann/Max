/*
 * MaxAgent: the program of MaxAgent.app, which launchd runs as the Max
 * LaunchAgent (dev.senoldogan.max.agent). It starts maxd, the Python engine
 * that lives outside the bundle, as its child and waits for it, so macOS
 * holds MaxAgent responsible for maxd: its privacy questions and System
 * Settings name MaxAgent, and the grants the owner gives it survive Python
 * updates. It never disclaims responsibility, never starts maxd through
 * `open`, and never double-forks. The signals launchd sends are handed on
 * to maxd, and the launcher ends as maxd ended, so launchd's KeepAlive
 * restarts it.
 *
 * Ported from Dot's dot_app.c. Dot's launcher was told the program to start;
 * MaxAgent starts exactly one path, with no candidate list and no fallback:
 *   ~/Library/Application Support/Max/engine/.venv/bin/maxd
 * `engine/` is a copy of the repo's engine project with its uv venv (in
 * development, a symlink to the checkout's `engine/`). A missing or
 * unexecutable file is a broken install: the launcher prints the full path
 * to stderr and exits 78 (EX_CONFIG) instead of searching elsewhere, and
 * the plist's ThrottleInterval keeps KeepAlive from spinning on it.
 *
 * The home directory comes from getpwuid, not $HOME, because a launchd agent
 * can start with a minimal environment. maxd is execed with no arguments
 * and an explicit, minimal environment: HOME, USER and LOGNAME from the
 * account, a PATH that can find `claude` and `uv` wherever their installers
 * put them (~/.local/bin, Homebrew on Apple silicon, Homebrew on Intel),
 * and LANG copied from this process when set. MAX_DATA_DIR is not honoured
 * here; maxd's own default is the same directory, and test setups run
 * maxd directly. MAX_SHELL_HELPER_PATH names the spawn helper embedded
 * beside this program in Max.app (Contents/Helpers/MaxShellHelper),
 * found from this program's own path; when it is not there or not
 * executable the variable is left unset and maxd's shell is unavailable,
 * with no fallback (task 321).
 *
 * Stdout and stderr go to ~/Library/Logs/Max/agent.log, which this program
 * opens itself and dup2s onto 1 and 2 before starting maxd, so maxd
 * inherits it. The plist carries no StandardOutPath/StandardErrorPath:
 * launchd does not expand "~" in them (measured on the Mac: the job never
 * runs, exit 78), and a static plist inside the bundle cannot carry a
 * per-user absolute path. At start, a log over 10 MB is renamed to
 * agent.log.1, replacing the old one, so the file cannot grow without
 * bound. If the directory or file cannot be made, the reason goes to the
 * original stderr and the launcher exits 73 (EX_CANTCREAT); there is no
 * fallback to /dev/null.
 */
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <pwd.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define START_WINDOW_SECONDS 600
#define START_LIMIT 3

static const int HANDED_ON[] = {SIGTERM, SIGINT, SIGHUP, SIGQUIT, SIGUSR1, SIGUSR2};
/* Darwin's pid_t fits in sig_atomic_t; the handler sees an atomic value. */
_Static_assert(sizeof(pid_t) <= sizeof(sig_atomic_t), "child PID fits in signal state");
static volatile sig_atomic_t child = 0;

static void hand_on(int signal_number) {
  int previous_errno = errno;
  pid_t target = (pid_t)child;
  if (target > 0) {
    (void)kill(target, signal_number);
  }
  errno = previous_errno;
}

/* Return with no signal forwarding possible after reaping. First observe
 * the exit without releasing the process ID, while signals can still be
 * handed to our child. Disarm forwarding before waitpid releases it. */
static int reap_child(pid_t started, const sigset_t *handed, int *status) {
  siginfo_t info;
  int observed;
  do {
    observed = waitid(P_PID, (id_t)started, &info, WEXITED | WNOWAIT);
  } while (observed < 0 && errno == EINTR);
  int wait_error = observed < 0 ? errno : 0;

  int blocked = sigprocmask(SIG_BLOCK, handed, NULL);
  child = 0;
  if (blocked < 0) {
    return -1;
  }
  if (wait_error != 0) {
    errno = wait_error;
    return -1;
  }
  pid_t reaped;
  do {
    reaped = waitpid(started, status, 0);
  } while (reaped < 0 && errno == EINTR);
  return reaped < 0 ? -1 : 0;
}

/* One mkdir of a path that may already exist; false, with the reason on the
 * original stderr, when it cannot be made. */
static bool make_directory(const char *path) {
  if (mkdir(path, 0700) == 0 || errno == EEXIST) {
    return true;
  }
  fprintf(stderr, "MaxAgent: cannot create %s: %s\n", path, strerror(errno));
  return false;
}

/* Opens ~/Library/Logs/Max/agent.log (rotating it to agent.log.1 first when
 * it is over 10 MB) and dup2s it onto stdout and stderr. False, with the
 * reason on the original stderr, when any of that cannot be done. */
static bool open_log(const char *home) {
  char directory[PATH_MAX];
  char log_path[PATH_MAX];
  char rotated[PATH_MAX];
  if (snprintf(directory, sizeof directory, "%s/Library/Logs/Max", home) >=
          (int)sizeof directory ||
      snprintf(log_path, sizeof log_path, "%s/agent.log", directory) >= (int)sizeof log_path ||
      snprintf(rotated, sizeof rotated, "%s/agent.log.1", directory) >= (int)sizeof rotated) {
    fprintf(stderr, "MaxAgent: log path under %s is too long\n", home);
    return false;
  }
  char parent[PATH_MAX];
  if (snprintf(parent, sizeof parent, "%s/Library", home) >= (int)sizeof parent ||
      !make_directory(parent) ||
      snprintf(parent, sizeof parent, "%s/Library/Logs", home) >= (int)sizeof parent ||
      !make_directory(parent) || !make_directory(directory)) {
    return false;
  }
  struct stat info;
  if (stat(log_path, &info) == 0 && info.st_size > 10 * 1024 * 1024 &&
      rename(log_path, rotated) != 0) {
    fprintf(stderr, "MaxAgent: cannot rotate %s: %s\n", log_path, strerror(errno));
    return false;
  }
  int log = open(log_path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
  if (log < 0) {
    fprintf(stderr, "MaxAgent: cannot open %s: %s\n", log_path, strerror(errno));
    return false;
  }
  if (dup2(log, STDOUT_FILENO) < 0 || dup2(log, STDERR_FILENO) < 0) {
    fprintf(stderr, "MaxAgent: cannot send output to %s: %s\n", log_path, strerror(errno));
    close(log);
    return false;
  }
  if (log > STDERR_FILENO) {
    close(log);
  }
  return true;
}

static int open_private(const char *path, int flags) {
  int fd = open(path, flags | O_NOFOLLOW | O_CLOEXEC, 0600);
  if (fd >= 0 && fchmod(fd, 0600) != 0) {
    int reason = errno;
    close(fd);
    errno = reason;
    return -1;
  }
  return fd;
}

static bool write_all(int fd, const char *data, size_t size) {
  size_t written = 0;
  while (written < size) {
    ssize_t count = write(fd, data + written, size - written);
    if (count > 0) {
      written += (size_t)count;
      continue;
    }
    if (count < 0 && errno == EINTR) {
      continue;
    }
    return false;
  }
  return true;
}

/* Task 838: logs and persists the ten-minute MaxAgent start rate; more than
 * START_LIMIT starts leaves a private marker in the data dir for maxd to push. */
static void record_start_rate(const char *home) {
  char directory[PATH_MAX], ledger[PATH_MAX], data[PATH_MAX], marker[PATH_MAX];
  if (snprintf(directory, sizeof directory, "%s/Library/Logs/Max", home) >=
          (int)sizeof directory ||
      snprintf(ledger, sizeof ledger, "%s/agent-starts", directory) >=
          (int)sizeof ledger ||
      snprintf(data, sizeof data, "%s/Library/Application Support/Max", home) >=
          (int)sizeof data ||
      snprintf(marker, sizeof marker, "%s/engine-crash-loop", data) >=
          (int)sizeof marker) {
    fprintf(stderr, "MaxAgent: cannot record start rate: path too long\n");
    return;
  }
  time_t now = time(NULL);
  time_t cutoff = now - START_WINDOW_SECONDS;
  struct tm utc, cutoff_utc;
  char now_iso[32], cutoff_iso[32];
  if (now == (time_t)-1 || gmtime_r(&now, &utc) == NULL || gmtime_r(&cutoff, &cutoff_utc) == NULL ||
      strftime(now_iso, sizeof now_iso, "%Y-%m-%dT%H:%M:%SZ", &utc) == 0 ||
      strftime(cutoff_iso, sizeof cutoff_iso, "%Y-%m-%dT%H:%M:%SZ", &cutoff_utc) == 0) {
    fprintf(stderr, "MaxAgent: cannot record start rate: time\n");
    return;
  }
  int fd = open_private(ledger, O_RDWR | O_CREAT);
  if (fd < 0) {
    fprintf(stderr, "MaxAgent: cannot record start rate: %s\n", strerror(errno));
    return;
  }
  char buffer[8192];
  ssize_t got = read(fd, buffer, sizeof buffer - 1);
  if (got < 0) {
    fprintf(stderr, "MaxAgent: cannot record start rate: %s\n", strerror(errno));
    close(fd);
    return;
  }
  buffer[got] = '\0';
  char kept[8192];
  size_t used = 0;
  int starts = 0;
  const char *cursor = buffer;
  while (*cursor != '\0') {
    const char *end = strchr(cursor, '\n');
    if (end == NULL) {
      break;
    }
    size_t length = (size_t)(end - cursor);
    if (length == strlen(now_iso) && cursor[10] == 'T' && cursor[19] == 'Z' &&
        strncmp(cursor, cutoff_iso, length) >= 0 && strncmp(cursor, now_iso, length) <= 0 &&
        used + length + 1 < sizeof kept) {
      memcpy(kept + used, cursor, length);
      kept[used + length] = '\n';
      used += length + 1;
      starts++;
    }
    cursor = end + 1;
  }
  size_t now_length = strlen(now_iso);
  if (used + now_length + 1 >= sizeof kept) {
    fprintf(stderr, "MaxAgent: cannot record start rate: ledger full\n");
    close(fd);
    return;
  }
  memcpy(kept + used, now_iso, now_length);
  kept[used + now_length] = '\n';
  used += now_length + 1;
  starts++;
  if (lseek(fd, 0, SEEK_SET) < 0 || ftruncate(fd, 0) != 0 ||
      !write_all(fd, kept, used)) {
    fprintf(stderr, "MaxAgent: cannot record start rate: %s\n", strerror(errno));
    close(fd);
    return;
  }
  close(fd);
  fprintf(stderr, "MaxAgent: start_rate starts_last_10m=%d threshold=%d\n", starts,
          START_LIMIT);
  if (starts > START_LIMIT) {
    int mark = open_private(marker, O_WRONLY | O_CREAT | O_TRUNC);
    if (mark < 0) {
      fprintf(stderr, "MaxAgent: cannot mark crash loop: %s\n", strerror(errno));
      return;
    }
    char count[32];
    int count_length = snprintf(count, sizeof count, "%d\n", starts);
    if (count_length < 0 || (size_t)count_length >= sizeof count ||
        !write_all(mark, count, (size_t)count_length)) {
      fprintf(stderr, "MaxAgent: cannot mark crash loop: %s\n", strerror(errno));
    }
    close(mark);
  }
}

/* Writes "<name>=<value>" into buffer; false when it does not fit. */
static bool setting(char *buffer, size_t size, const char *name, const char *value) {
  return snprintf(buffer, size, "%s=%s", name, value) < (int)size;
}

/* KeepAlive replacements cannot take the running lock while an update holds
 * the gate. The child inherits the running lock, not the short-lived gate. */
static int shared_lock(const char *directory, const char *name) {
  char lock_path[PATH_MAX];
  if (snprintf(lock_path, sizeof lock_path, "%s/%s", directory, name) >=
          (int)sizeof lock_path) {
    return -1;
  }
  int fd = open(lock_path, O_NOFOLLOW | O_CREAT | O_RDWR, 0600);
  if (fd < 0) {
    return -1;
  }
  if (flock(fd, LOCK_SH | LOCK_NB) != 0) {
    int reason = errno;
    close(fd);
    errno = reason;
    return -1;
  }
  return fd;
}

static int hold_engine_lock(const char *home) {
  char directory[PATH_MAX];
  if (snprintf(directory, sizeof directory, "%s/Library/Application Support", home) >=
          (int)sizeof directory || !make_directory(directory) ||
      snprintf(directory, sizeof directory, "%s/Library/Application Support/Max", home) >=
          (int)sizeof directory || !make_directory(directory)) {
    return -1;
  }
  int gate = shared_lock(directory, ".engine-gate.lock");
  if (gate < 0) {
    fprintf(stderr, "MaxAgent: cannot enter engine gate: %s\n", strerror(errno));
    return -1;
  }
  int running = shared_lock(directory, ".engine-running.lock");
  if (running < 0) {
    fprintf(stderr, "MaxAgent: cannot lock the engine: %s\n", strerror(errno));
  }
  close(gate);
  return running;
}

/* The spawn helper's path, from this program's own location:
 * Max.app/Contents/Library/LoginItems/MaxAgent.app/Contents/MacOS/MaxAgent
 * sits six components below Max.app/Contents, and the helper is
 * Contents/Helpers/MaxShellHelper. The expected suffix is checked
 * before it is trusted, so a MaxAgent run from anywhere else (a build
 * folder, a copy) leaves the shell unavailable instead of pointing maxd
 * at whatever sits at the computed path. False when there is no helper
 * to name. */
static bool shell_helper_path(char *buffer, size_t size) {
  static const char suffix[] = "/Library/LoginItems/MaxAgent.app/Contents/MacOS/MaxAgent";
  char own[PATH_MAX];
  uint32_t length = sizeof own;
  if (_NSGetExecutablePath(own, &length) != 0) {
    return false;
  }
  size_t own_length = strlen(own);
  size_t suffix_length = strlen(suffix);
  if (own_length <= suffix_length || strcmp(own + own_length - suffix_length, suffix) != 0) {
    return false;
  }
  own[own_length - suffix_length] = '\0';
  if (snprintf(buffer, size, "%s/Helpers/MaxShellHelper", own) >= (int)size) {
    return false;
  }
  return access(buffer, X_OK) == 0;
}

int main(void) {
  struct passwd *account = getpwuid(getuid());
  if (account == NULL || account->pw_dir == NULL || account->pw_dir[0] == '\0' ||
      account->pw_name == NULL || account->pw_name[0] == '\0') {
    fprintf(stderr, "MaxAgent: cannot find the account for uid %d\n", (int)getuid());
    return 78;
  }
  if (!open_log(account->pw_dir)) {
    return 73;
  }
  char program[PATH_MAX];
  if (snprintf(program, sizeof program,
               "%s/Library/Application Support/Max/engine/.venv/bin/maxd",
               account->pw_dir) >= (int)sizeof program) {
    fprintf(stderr, "MaxAgent: engine path under %s is too long\n", account->pw_dir);
    return 78;
  }
  int engine_lock = hold_engine_lock(account->pw_dir);
  if (engine_lock < 0) {
    return 75;
  }
  record_start_rate(account->pw_dir);
  if (access(program, X_OK) != 0) {
    fprintf(stderr, "MaxAgent: cannot execute %s: %s\n", program, strerror(errno));
    return 78;
  }
  char home[PATH_MAX];
  char user[256];
  char logname[256];
  char path[PATH_MAX];
  char lang[256];
  if (!setting(home, sizeof home, "HOME", account->pw_dir) ||
      !setting(user, sizeof user, "USER", account->pw_name) ||
      !setting(logname, sizeof logname, "LOGNAME", account->pw_name) ||
      snprintf(path, sizeof path,
               "PATH=%s/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
               account->pw_dir) >= (int)sizeof path) {
    fprintf(stderr, "MaxAgent: environment for %s is too long\n", program);
    return 78;
  }
  char helper[PATH_MAX];
  char helper_setting[PATH_MAX];
  char *environment[] = {home, user, logname, path, NULL, NULL, NULL};
  int next = 4;
  const char *inherited_lang = getenv("LANG");
  if (inherited_lang != NULL && inherited_lang[0] != '\0' &&
      setting(lang, sizeof lang, "LANG", inherited_lang)) {
    environment[next++] = lang;
  }
  if (shell_helper_path(helper, sizeof helper) &&
      setting(helper_setting, sizeof helper_setting, "MAX_SHELL_HELPER_PATH", helper)) {
    environment[next++] = helper_setting;
  }
  char *arguments[] = {program, NULL};
  sigset_t handed;
  sigset_t before;
  sigemptyset(&handed);
  for (size_t index = 0; index < sizeof HANDED_ON / sizeof HANDED_ON[0]; index++) {
    sigaddset(&handed, HANDED_ON[index]);
  }
  /* The signals are blocked before hand_on is installed: until then one ends
   * this program by its default action, and from then on one waits, pending,
   * until child is set and it can be handed on. hand_on never runs while
   * child is 0, so no signal is caught and dropped. maxd starts with the
   * signal mask this program started with and the default actions. */
  if (sigprocmask(SIG_BLOCK, &handed, &before) < 0) {
    fprintf(stderr, "MaxAgent: cannot block launcher signals: %s\n", strerror(errno));
    return 71;
  }
  struct sigaction action;
  memset(&action, 0, sizeof action);
  sigemptyset(&action.sa_mask);
  /* Ignored SIGCHLD can survive exec and auto-reap a child, defeating the
   * PID lifetime guarantee. Restore explicit reaping before spawning. */
  action.sa_handler = SIG_DFL;
  if (sigaction(SIGCHLD, &action, NULL) < 0) {
    fprintf(stderr, "MaxAgent: cannot prepare child wait: %s\n", strerror(errno));
    return 71;
  }
  action.sa_handler = hand_on;
  for (size_t index = 0; index < sizeof HANDED_ON / sizeof HANDED_ON[0]; index++) {
    if (sigaction(HANDED_ON[index], &action, NULL) < 0) {
      fprintf(stderr, "MaxAgent: cannot install signal forwarding: %s\n", strerror(errno));
      return 71;
    }
  }
  posix_spawnattr_t attributes;
  posix_spawnattr_init(&attributes);
  posix_spawnattr_setsigmask(&attributes, &before);
  posix_spawnattr_setsigdefault(&attributes, &handed);
  posix_spawnattr_setflags(&attributes, POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF);
  pid_t started = 0;
  int failed = posix_spawn(&started, program, NULL, &attributes, arguments, environment);
  posix_spawnattr_destroy(&attributes);
  if (failed != 0) {
    fprintf(stderr, "MaxAgent: cannot start %s: %s\n", program, strerror(failed));
    return 71;
  }
  child = (sig_atomic_t)started;
  sigprocmask(SIG_SETMASK, &before, NULL);
  int status = 0;
  if (reap_child(started, &handed, &status) < 0) {
    fprintf(stderr, "MaxAgent: cannot wait for %s: %s\n", program, strerror(errno));
    return 71;
  }
  close(engine_lock);
  if (WIFSIGNALED(status)) {
    int terminating = WTERMSIG(status);
    signal(terminating, SIG_DFL);
    sigset_t signal_to_raise;
    sigemptyset(&signal_to_raise);
    sigaddset(&signal_to_raise, terminating);
    sigprocmask(SIG_UNBLOCK, &signal_to_raise, NULL);
    raise(terminating);
  }
  return WIFEXITED(status) ? WEXITSTATUS(status) : 70;
}
