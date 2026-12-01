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
output=$("$CHECK_SCRIPT" "$CHECK_TIER" --verify --verify-plan) || status=$?
printf '%s\n' "$output"
checks=$(awk '$1 == "select" && $2 == "check" { print $3 }' <<<"$output" | sort -u | paste -sd , -)
suites=$(awk '$1 == "select" && $2 == "suite" { print $3 }' <<<"$output" | sort -u | paste -sd , -)
case "$status" in
	0)
		if [[ -n $checks$suites ]] || grep -q '^missing ' <<<"$output"; then
			echo "::error::Verification returned a unit selection with a passing status" >&2
			exit 2
		fi
		missing=false
		;;
	1)
		if [[ -z $checks$suites ]] || ! grep -q '^missing ' <<<"$output"; then
			echo "::error::Verification failed without a unit selection" >&2
			exit 2
		fi
		[[ $REQUIRE_PASSES != true ]] || exit 1
		missing=true
		;;
	*) exit "$status" ;;
esac
printf 'missing=%s\nchecks=%s\nsuites=%s\n' "$missing" "$checks" "$suites" >>"$GITHUB_OUTPUT"
