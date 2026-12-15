#!/usr/bin/env python3
"""Check the iPhone to Mac parity matrix in docs/mac-parity.md.

Every feature task 578's parity matrix must list is a row once; each row names
either `MISSING` or at least one repository file, and each named file exists;
no row is left without a design reference or a gap. The matrix is read from the
code by hand, so this check keeps it from drifting away from the tree: a file
that is renamed or deleted fails here.

Usage: check-mac-parity.py <matrix.md> <repository root>
"""

import os
import sys

# The features message 3266 names, in its order.
REQUIRED = [
    "Chat screen",
    "Composer and attachments",
    "Approval card",
    "Live card",
    "Profile segments",
    "Soul and Memory",
    "Feed",
    "Ideas",
    "Goals",
    "Schedules",
    "Settings pages",
    "Pairing",
    "Notifications and answers",
    "Drawer",
    "Search",
    "Activity",
    "Voice",
    "Library",
]

HEADER = ["iPhone feature", "Mac counterpart", "design/macos.md", "Gap"]


def rows_of(lines):
    """The matrix rows: cells of every table line under `## Matrix`."""
    rows, inside = [], False
    for line in lines:
        if line.startswith("## "):
            inside = line.strip() == "## Matrix"
            continue
        if inside and line.startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            # The separator line under the header is not a row.
            if all(set(cell) <= {"-", ":"} and cell for cell in cells):
                continue
            rows.append(cells)
    return rows


def paths_in(cell):
    """The `backticked` repository paths a cell names."""
    found, rest = [], cell
    while "`" in rest:
        _, rest = rest.split("`", 1)
        if "`" not in rest:
            break
        path, rest = rest.split("`", 1)
        if "/" in path:
            found.append(path)
    return found


def main(argv):
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    matrix_path, root = argv[1], argv[2]
    with open(matrix_path, encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    rows = rows_of(lines)
    problems = []
    if not rows or [cell.lower() for cell in rows[0]] != [cell.lower() for cell in HEADER]:
        problems.append(f"the Matrix table's header is not: {' | '.join(HEADER)}")
    seen = {}
    for cells in rows[1:]:
        if len(cells) != len(HEADER):
            problems.append(f"a row has {len(cells)} cells, not {len(HEADER)}: {' | '.join(cells)}")
            continue
        feature, counterpart, design, gap = cells
        name = next((item for item in REQUIRED if feature.startswith(item)), None)
        if name is None:
            problems.append(f"a row names no required feature: {feature}")
            continue
        seen[name] = seen.get(name, 0) + 1
        if counterpart.startswith("MISSING"):
            pass
        else:
            paths = paths_in(counterpart)
            if not paths:
                problems.append(f"{name}: the Mac counterpart is neither MISSING nor a file")
            for path in paths:
                if not os.path.isfile(os.path.join(root, path)):
                    problems.append(f"{name}: {path} does not exist")
        if not design:
            problems.append(f"{name}: no design/macos.md reference")
        if not gap:
            problems.append(f"{name}: no gap line")
    for name in REQUIRED:
        count = seen.get(name, 0)
        if count == 0:
            problems.append(f"{name}: no row")
        elif count > 1:
            problems.append(f"{name}: {count} rows, expected one")
    for problem in problems:
        print(problem)
    if problems:
        print(f"{len(problems)} problem(s) in {matrix_path}")
        return 1
    print(f"{len(REQUIRED)} rows checked in {matrix_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
