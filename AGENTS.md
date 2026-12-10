# Max

Personal AI assistant for macOS and iOS only. Architecture is being decided; this file gains
setup/test/lint/run commands once the scaffold lands.

## Rules

- Everything in the repo is English: code, comments, commits, PRs, branch names.
- Code arrives through pull requests from a branch (`feat/…`, `fix/…`, `chore/…`); never push to `main`.
- Commits follow Conventional Commits.
- `defaults/SOUL.md` and `defaults/MEMORY.md` are product content shipped to every new install;
  change them only in a PR that says why.
- Never commit secrets, API keys, `.env` files or provider credentials.
