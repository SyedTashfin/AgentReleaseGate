#!/bin/sh
# Developer-owned local checkout and report. Never installs Hermes or downloads a model.
set -eu
[ "$#" -eq 2 ] || { echo "Usage: $0 HERMES_CHECKOUT REPORT" >&2; exit 2; }
hermes=$(cd "$1" && pwd -P)
report_dir=$(cd "$(dirname "$2")" && pwd -P)
report="$report_dir/$(basename "$2")"
script=$(cd "$(dirname "$0")" && pwd -P)
repo=$(cd "$script/../.." && pwd -P)
case "$(git -C "$hermes" rev-parse HEAD)" in
  064c0c9df2d1*) ;;
  *) echo "Unsupported Hermes source revision; verify native client compatibility first." >&2; exit 2;;
esac
[ -x "$hermes/venv/bin/python" ] && [ -x "$repo/.venv/bin/python" ] && [ -f "$report" ] ||
  { echo "Existing Hermes and project virtual environments and report required." >&2; exit 2; }
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT HUP INT TERM
mkdir -p "$temp/home/.hermes"
cd "$hermes"
env -i HOME="$temp/home" HERMES_HOME="$temp/home/.hermes" PATH="/usr/bin:/bin:/usr/sbin:/sbin" TERM=dumb PYTHONPATH="$hermes" \
  "$hermes/venv/bin/python" "$script/probe_release_evidence.py" "$repo/.venv/bin/python" "$report"
