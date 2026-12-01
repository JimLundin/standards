set -euo pipefail

case "$CHECK_TIER" in
	commit | step | release) ;;
	*) echo "::error::Unknown standards tier $CHECK_TIER" >&2; exit 2 ;;
esac

actual=$(git rev-parse HEAD)
changes=$(git status --porcelain --untracked-files=all)
if [[ $actual != "$EXPECTED_COMMIT" || -n $changes ]]; then
	echo "::error::Expected a clean checkout of $EXPECTED_COMMIT, found $actual" >&2
	exit 2
fi

status=0
plan=$(mktemp)
trap 'rm -f -- "$plan"' EXIT
"$CHECK_SCRIPT" "$CHECK_TIER" --verify-plan >"$plan" || status=$?
standards=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)
if ! selection=$(uv run --frozen -q --project "$standards/checks" python -I -m checks \
	verify-plan github "$status" <"$plan"); then
	echo "::error::Invalid verification plan: $selection" >&2
	exit 2
fi
case "$status" in
	0) ;;
	1) [[ $REQUIRE_PASSES != true ]] || exit 1 ;;
	*) exit "$status" ;;
esac
printf '%s\n' "$selection" >>"$GITHUB_OUTPUT"
