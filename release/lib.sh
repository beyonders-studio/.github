# shellcheck shell=bash
# Helpers the release scripts share. cut, backport and tag source it; it is
# never run on its own.

die() {
    echo "::error::$*" >&2
    exit 1
}

warn() {
    echo "::warning::$*" >&2
}

# A whole number, checked character by character.
is_number() {
    [[ -n "$1" && "$1" != *[!0-9]* ]]
}

# Whether $1 is a version of the form X.Y.Z.
is_version() {
    local major minor patch rest
    IFS=. read -r major minor patch rest <<<"$1"
    is_number "$major" && is_number "$minor" && is_number "$patch" && [[ -z "$rest" && "$1" != *. ]]
}

# The version after $1 for a patch, minor or major release.
next_version() {
    is_version "$1" || die "'$1' is not a version of the form X.Y.Z."
    local major minor patch
    IFS=. read -r major minor patch <<<"$1"
    case "$2" in
        patch) echo "$major.$minor.$((10#$patch + 1))" ;;
        minor) echo "$major.$((10#$minor + 1)).0" ;;
        major) echo "$((10#$major + 1)).0.0" ;;
        *) die "'$2' is not patch, minor or major." ;;
    esac
}

# A release's tag: v<version> for the repository, <name>-v<version> for one
# of its packages. With no version, what every such tag starts with.
tag_for() {
    if [[ -z "$1" ]]; then echo "v$2"; else echo "$1-v$2"; fi
}

# The version a release tag names: what follows its last -v, or its leading v.
version_of_tag() {
    local version
    case "$1" in
        *-v*) version="${1##*-v}" ;;
        v*) version="${1#v}" ;;
        *) return 1 ;;
    esac
    is_version "$version" || return 1
    echo "$version"
}

# A package is named by its folder and by what its tags are called, both or
# neither; neither is the repository itself.
check_package() {
    local package="$1" name="$2"
    [[ -z "$package" && -z "$name" ]] && return 0
    [[ -n "$package" && -n "$name" ]] || die "A package needs both its folder and its name."
    [[ "$package" != /* && "$package" != *..* && "$package" != *[!a-zA-Z0-9._/-]* ]] \
        || die "'$package' is not a folder in the repository."
    [[ "$name" != *[!a-z0-9-]* && "$name" != -* ]] || die "'$name' is not a package name (a-z, 0-9 and -)."
}

# A path inside the package's folder, which is . for the repository itself.
in_package() {
    if [[ "$1" == . ]]; then echo "$2"; else echo "$1/$2"; fi
}

# The package's version at a commit: its VERSION file, else package.json's.
read_version() {
    local ref="$1" dir="$2" file
    file=$(in_package "$dir" VERSION)
    if git cat-file -e "$ref:$file" 2>/dev/null; then
        git show "$ref:$file" | tr -d '[:space:]'
        return
    fi
    file=$(in_package "$dir" package.json)
    git cat-file -e "$ref:$file" 2>/dev/null || die "$dir has no VERSION or package.json."
    git show "$ref:$file" | python3 -c 'import json, sys; print(json.load(sys.stdin)["version"])'
}

# Set the package's version in the checkout, in the file read_version read.
write_version() {
    local dir="$1" version="$2" file
    file=$(in_package "$dir" VERSION)
    if [[ -f "$file" ]]; then
        echo "$version" >"$file"
        return
    fi
    file=$(in_package "$dir" package.json)
    NEW_VERSION="$version" python3 - "$file" <<'PY'
import json, os, re, sys

path = sys.argv[1]
text = open(path).read()
current = json.loads(text)["version"]
# Only the version's own text changes, so the file keeps its formatting.
pattern = r'("version"\s*:\s*")' + re.escape(current) + '"'
changed, count = re.subn(pattern, lambda m: m.group(1) + os.environ["NEW_VERSION"] + '"', text, count=1)
if count != 1:
    sys.exit(f"{path}: its version could not be found to change")
open(path, "w").write(changed)
PY
}

# The repository's own release steps (scripts/release/prepare, when it has
# one) for the version a release branch holds: whatever else moves with it.
# Run again after a backport, so it must change nothing the second time.
run_prepare() {
    [[ -x scripts/release/prepare ]] || return 0
    RELEASE_VERSION="$1" RELEASE_PACKAGE="$2" RELEASE_NAME="$3" RELEASE_FORCE_NATIVE="${4:-false}" \
        scripts/release/prepare
}

# The open pull requests from a release branch: "branch base number" a line.
open_releases() {
    gh pr list --state open --limit 100 --json headRefName,baseRefName,number | python3 -c '
import json, sys
for pr in json.load(sys.stdin):
    if pr["headRefName"].startswith("release/"):
        print(pr["headRefName"], pr["baseRefName"], pr["number"])
'
}

# Whether the repository has a label, so a pull request can carry it.
has_label() {
    gh label list --limit 200 --json name | LABEL="$1" python3 -c '
import json, os, sys
sys.exit(0 if any(label["name"] == os.environ["LABEL"] for label in json.load(sys.stdin)) else 1)
'
}

# Stop when a commit's checks failed; warn while they still run.
check_ci() {
    local sha="$1" state
    state=$(gh api "repos/{owner}/{repo}/commits/$sha/status" | python3 -c 'import json, sys; print(json.load(sys.stdin)["state"])')
    [[ "$state" != failure && "$state" != error ]] || die "Checks failed on $(git rev-parse --short "$sha"): fix them before releasing."
    state=$(gh api "repos/{owner}/{repo}/commits/$sha/check-runs?per_page=100" | python3 -c '
import json, sys
runs = json.load(sys.stdin)["check_runs"]
if any(run["conclusion"] in ("failure", "timed_out") for run in runs):
    print("failure")
elif any(run["status"] != "completed" for run in runs):
    print("pending")
else:
    print("success")
')
    [[ "$state" != failure ]] || die "Checks failed on $(git rev-parse --short "$sha"): fix them before releasing."
    [[ "$state" != pending ]] || warn "Checks are still running on $(git rev-parse --short "$sha")."
}
