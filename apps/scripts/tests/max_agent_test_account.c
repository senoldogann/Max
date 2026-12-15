/* A throwaway launcher may resolve only the test's private account path. */
#include <pwd.h>
#include <stdint.h>
#include <stdlib.h>

struct passwd *fixture_getpwuid(uid_t uid) {
  (void)uid;
  static struct passwd account;
  char *home = getenv("MAX_SIGNAL_TEST_HOME");
  if (home == NULL || home[0] != '/') {
    return NULL;
  }
  account.pw_name = "launcher-fixture";
  account.pw_dir = home;
  return &account;
}

#ifndef __APPLE__
/* The fixture is never embedded in an app, so there is no shell helper. */
int _NSGetExecutablePath(char *path, uint32_t *length) {
  (void)path;
  (void)length;
  return -1;
}
#endif
