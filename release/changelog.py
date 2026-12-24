"""The changelog edits a release makes, for the cut and backport scripts.

A changelog keeps entries under "## [Unreleased]" until a release names that
section "## [X.Y.Z] - <date>". Inside a section, entries sit under "### "
headings; an entry is a "- " line and the lines after it up to the next entry
or heading. Edits insert lines and leave every other line as it was.

    changelog.py notes FILE|-                 the [Unreleased] section's body
    changelog.py stamp FILE VERSION DATE      name [Unreleased] for a release,
                                              less what earlier ones shipped
    changelog.py section FILE VERSION REPO REF
                                              a release's section, its pictures
                                              linked at REF, for a pull request
    changelog.py port FILE COMMIT             add the entries COMMIT added under
                                              [Unreleased] to FILE's [Unreleased]
    changelog.py fold FILE VERSION            move FILE's [Unreleased] entries
                                              into the release's section
"""

import os
import re
import subprocess
import sys


def bounds(lines, name):
    """Section [name]: the index of its heading and of the next section's."""
    key = f"## [{name}]".lower()
    for start, line in enumerate(lines):
        if line.strip().lower().startswith(key):
            end = next(
                (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
                len(lines),
            )
            return start, end
    return None


def entries(body):
    """A section's body as [(heading, [entry, ...]), ...], an entry its lines.

    Entries before the first "### " heading have the heading None.
    """
    groups, heading, entry = [], None, []

    def flush():
        while entry and not entry[-1].strip():
            entry.pop()
        if entry:
            group = next((g for g in groups if g[0] == heading), None)
            if group is None:
                group = (heading, [])
                groups.append(group)
            group[1].append(list(entry))
        entry.clear()

    for line in body:
        if line.startswith("### "):
            flush()
            heading = line[4:].strip()
        elif line.startswith("- "):
            flush()
            entry.append(line)
        elif entry:
            entry.append(line)
    flush()
    return groups


def loose_lines(body):
    """Lines of a section's body that are neither headings nor in an entry."""
    loose, in_entry = [], False
    for line in body:
        if line.startswith("### "):
            in_entry = False
        elif line.startswith("- "):
            in_entry = True
        elif line.strip() and not in_entry:
            loose.append(line)
    return loose


def insert(lines, name, heading, items):
    """Insert entries at the end of heading's block in section [name]."""
    start, end = bounds(lines, name)
    if heading is None:
        head = start
    else:
        head = next(
            (i for i in range(start + 1, end) if lines[i].startswith("### ") and lines[i][4:].strip() == heading),
            None,
        )
    if head is None:
        # A heading the section doesn't have yet goes at its end.
        stop = end
        while stop > start + 1 and not lines[stop - 1].strip():
            stop -= 1
        block = ["", f"### {heading}", ""]
        for i, item in enumerate(items):
            block += ([""] if i and len(item) > 1 else []) + item
        lines[stop:stop] = block
        return

    stop = next((i for i in range(head + 1, end) if lines[i].startswith("### ")), end)
    while stop > head + 1 and not lines[stop - 1].strip():
        stop -= 1
    block = lines[head + 1 : stop]
    present = [item for _, group in entries(block) for item in group]
    # Entries kept apart by blank lines get one before each added entry too.
    spaced = any(
        not block[i - 1].strip() and any(line.startswith("- ") for line in block[:i - 1])
        for i, line in enumerate(block)
        if line.startswith("- ") and i
    )
    added = []
    for item in items:
        if item in present:
            continue
        if spaced and (present or added):
            added.append("")
        added += item
    if not added:
        return
    if stop == head + 1:
        added = [""] + added
    lines[stop:stop] = added


def read(path):
    if path == "-":
        return sys.stdin.read().splitlines()
    with open(path) as f:
        return f.read().splitlines()


def write(path, lines):
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


def git_show(ref, path):
    done = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, text=True)
    return done.stdout.splitlines() if done.returncode == 0 else []


def unreleased(lines):
    found = bounds(lines, "unreleased")
    return entries(lines[found[0] + 1 : found[1]]) if found else []


def notes(path):
    lines = read(path)
    found = bounds(lines, "unreleased")
    if found:
        print("\n".join(lines[found[0] + 1 : found[1]]).strip())


def drop_released(lines, found):
    """Drop the [Unreleased] entries an earlier release already lists.

    A fix backported into a release stays under [Unreleased] on the default
    branch too, and would otherwise ship in the next release's notes again.
    A heading left with no entries goes with them.
    """
    seen, start = set(), found[1]
    while start < len(lines):
        end = next((j for j in range(start + 1, len(lines)) if lines[j].startswith("## ")), len(lines))
        seen.update(tuple(item) for _, items in entries(lines[start + 1 : end]) for item in items)
        start = end
    blocks = [[None, []]]
    for line in lines[found[0] + 1 : found[1]]:
        if line.startswith("### "):
            blocks.append([line, []])
        else:
            blocks[-1][1].append(line)
    kept = []
    for heading, block in blocks:
        out, i, dropped = [], 0, False
        while i < len(block):
            if not block[i].startswith("- "):
                out.append(block[i])
                i += 1
                continue
            j = next((k for k in range(i + 1, len(block)) if block[k].startswith("- ")), len(block))
            k = j
            while k > i + 1 and not block[k - 1].strip():
                k -= 1
            if tuple(block[i:k]) in seen:
                dropped = True
            else:
                out += block[i:j]
            i = j
        if dropped and heading and not any(line.strip() for line in out):
            continue
        kept += ([heading] if heading else []) + out
    lines[found[0] + 1 : found[1]] = kept


def stamp(path, version, date):
    lines = read(path)
    found = bounds(lines, "unreleased")
    if not found:
        sys.exit(f"{path} has no ## [Unreleased] section")
    drop_released(lines, found)
    lines[found[0] + 1 : found[0] + 1] = ["", f"## [{version}] - {date}"]
    write(path, lines)


def section(path, version, repo, ref):
    lines = read(path)
    found = bounds(lines, version)
    if not found:
        sys.exit(f"{path} has no ## [{version}] section")
    folder = os.path.dirname(path)

    # A pull request resolves a relative picture against its own URL, so each
    # one is pointed at the commit instead.
    def absolute(match):
        target = os.path.normpath(os.path.join(folder, match.group(2)))
        return f"{match.group(1)}https://github.com/{repo}/raw/{ref}/{target})"

    picture = re.compile(r"(!\[[^\]]*\]\()(?!https?://|/|#)([^)\s]+)\)")
    print("\n".join(picture.sub(absolute, line) for line in lines[found[0] : found[1]]).strip())


def port(path, commit):
    before = dict(unreleased(git_show(f"{commit}^1", path)))
    lines = read(path)
    if not bounds(lines, "unreleased"):
        sys.exit(f"{path} has no ## [Unreleased] section")
    for heading, items in unreleased(git_show(commit, path)):
        new = [item for item in items if item not in before.get(heading, [])]
        if new:
            insert(lines, "unreleased", heading, new)
    write(path, lines)


def fold(path, version):
    lines = read(path)
    found = bounds(lines, "unreleased")
    if not found or not bounds(lines, version):
        sys.exit(f"{path} has no ## [Unreleased] or ## [{version}] section")
    body = lines[found[0] + 1 : found[1]]
    moved = entries(body)
    if not moved:
        return
    if loose_lines(body):
        sys.exit(f"{path}: [Unreleased] holds text that isn't an entry; move it by hand")
    lines[found[0] + 1 : found[1]] = [""]
    for heading, items in moved:
        insert(lines, version, heading, items)
    write(path, lines)


def main(argv):
    commands = {"notes": (notes, 1), "stamp": (stamp, 3), "section": (section, 4), "port": (port, 2), "fold": (fold, 2)}
    if len(argv) < 2 or argv[1] not in commands or len(argv) - 2 != commands[argv[1]][1]:
        sys.exit(__doc__)
    command, _ = commands[argv[1]]
    command(*argv[2:])


if __name__ == "__main__":
    main(sys.argv)
