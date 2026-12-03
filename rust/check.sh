#!/usr/bin/env bash
set -uo pipefail

standards=$(cd "$(dirname "$0")" && pwd)
source "$standards/../lib.sh"
arguments "$@"
cd "$project" || exit 2
begin rust
source "$standards/build.sh"

cargo=(cargo +nightly)
if existing rust-toolchain rust-toolchain.toml >/dev/null; then
	cargo=(cargo)
fi
if ! clippy_config=$(existing clippy.toml .clippy.toml); then
	clippy_config=$standards/clippy.toml
fi
format=()
if ! existing rustfmt.toml .rustfmt.toml >/dev/null; then
	format=(-- --config-path "$(native "$standards/rustfmt.toml")")
fi
if grep -qsE '^\[(workspace\.)?lints' Cargo.toml; then
	lints=(-D clippy::disallowed_types -D clippy::disallowed_methods -D clippy::disallowed_macros)
else
	mapfile -t lints < <(awk '
		/^\[lints\.rust\]/ { prefix = ""; on = 1; next }
		/^\[lints\.clippy\]/ { prefix = "clippy::"; on = 1; next }
		/^\[/ { on = 0 }
		on && match($0, /"(allow|warn|deny|forbid)"/) {
			print "-" toupper(substr($0, RSTART + 1, 1))
			print prefix $1
		}
	' "$standards/Cargo.fragment.toml")
fi

if full; then
	export PROPTEST_CASES=1024
elif ! grep -qs PROPTEST_CASES .cargo/config.toml; then
	export PROPTEST_CASES=16
fi
mutation=()
if [ ! -e .cargo/mutants.toml ]; then
	mutation+=(--config "$(native "$standards/mutants.toml")")
	if ! grep -qs '^\[profile\.mutants\]' Cargo.toml; then
		mutation+=(--profile test)
	fi
fi
core_target=wasm32v1-none

measure_in_worktree=
if { chosen shell || chosen shell-share || { full && chosen mutation; }; } &&
	! dry && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
	measure_in_worktree=1
	listing "$logs/measure-listing" || rm -f "$logs/measure-listing"
fi

metadata=$(native "$logs/metadata.json")
listed=1
libraries=()
described=()
if "${cargo[@]}" metadata --no-deps --format-version 1 >"$logs/metadata.json"; then
	layering=$(checks core-libraries "$metadata")
	listed=$?
	mapfile -t libraries < <(grep . <<<"$layering")
	described=("--metadata=$metadata")
fi

if [ -n "$verify_plan" ] && ((listed != 0)); then
	echo "${layering:-cargo metadata failed}" >&2
	exit 2
fi

# The tests run under nextest, the runner tools.env pins, so the test key
# holds that runner whatever is installed: a machine without cargo-nextest
# takes the key a machine with it recorded, and verifies without it. Running
# the tests without it skips or fails them, as any missing tool does.
tests=(nextest run)
test_options=(--no-fail-fast --no-tests=warn --hide-progress-bar --status-level pass)
nextest_config=()
mutation+=(--test-tool nextest)
if ! dry; then
	checks nextest-config >"$logs/nextest.toml"
	if [ -s "$logs/nextest.toml" ]; then
		nextest_config=(--tool-config-file "standards:$(native "$logs/nextest.toml")")
		test_options+=("${nextest_config[@]}" --final-status-level flaky)
	fi
fi
if full; then
	test_options+=(--run-ignored all)
fi
test_check=test
if full; then
	test_check=test-release
fi
pinned NEXTEST cargo-nextest "cargo install --locked cargo-nextest@{}" cargo nextest --version
pinned SCCACHE sccache "cargo install --locked sccache@{}" sccache --version
pinned RUST_DECISIONS rust-decisions \
	"cargo install --locked --path $(native "$standards/measure")" rust-decisions --version
# A check's key holds the pinned version of the tool it runs; the
# toolchain's covers rustfmt and clippy.
versions=(
	"--tool=$test_check=${tests[0]} ${pins[NEXTEST]}"
	"--tool=shell=${pins[RUST_DECISIONS]}"
	"--tool=shell-share=${pins[RUST_DECISIONS]}"
)
if full; then
	pinned CARGO_MUTANTS cargo-mutants "cargo install --locked cargo-mutants@{}" cargo mutants --version
	pinned CARGO_MACHETE cargo-machete "cargo install --locked cargo-machete@{}" cargo machete --version
	versions+=(
		"--tool=mutation=${pins[CARGO_MUTANTS]}"
		"--tool=unused-dependencies=${pins[CARGO_MACHETE]}"
	)
fi
scan_versions
units "--toolchain=$("${cargo[@]}" -V 2>&1; "${cargo[@]/cargo/rustc}" -V 2>&1)" \
	"${described[@]}" "${versions[@]}" \
	--project=exceptions,format,shell-share,doctest,mutation,unused-dependencies,duplication,volume \
	--package=lint,core,api,shell,test,test-release

measure_standards=$standards_tree

configure_clippy() (
	local layer=$1 directory=$2 work
	mkdir -p "$directory" || return
	work=$(mktemp -d "$directory/.XXXXXX") || return
	trap 'rm -rf -- "$work"' EXIT
	checks clippy-config "$(native "$clippy_config")" "$(native "$standards/clippy.toml")" \
		"$(native "$work/clippy.toml")" "$layer" || return
	cmp -s "$work/clippy.toml" "$directory/clippy.toml" ||
		mv -f "$work/clippy.toml" "$directory/clippy.toml"
)

# The package checks run over the whole workspace, so that cargo resolves
# features once and rebuilds only what changed; `-p` would resolve each
# selection's features apart. Their findings are credited to packages by
# file, and cargo's messages of what it built say which packages it reached.
lint() {
	configure_clippy lint "$logs/lint" || return
	CLIPPY_CONF_DIR=$(native "$logs/lint") "${cargo[@]}" clippy --workspace --keep-going --all-targets \
		--message-format=json-render-diagnostics -- "${lints[@]}" >"$logs/lint.jsonl"
}

core() {
	local output status=0 packages=() library files checkout key config completed=()
	for library in "${libraries[@]}"; do
		packages+=(-p "$library")
	done
	# Lints only report here, so one library's findings don't stop its
	# dependents from building; rust-core decides which of them fail.
	checkout=$(pwd -P) || return
	key=$(printf '%s' "$checkout" | sha256sum) || return
	config="$(cache_root)/clippy/${key%% *}/core"
	configure_clippy core "$config" || return
	output=$(CLIPPY_CONF_DIR=$(native "$config") "${cargo[@]}" clippy --keep-going --lib \
		--target "$core_target" --all-features --message-format=json \
		"${packages[@]}" -- --cap-lints warn 2>&1 >"$logs/core.jsonl") || status=$?
	echo "$output"
	if grep -q 'may not be installed' <<<"$output"; then
		echo "rustup target add $core_target"
		return "$status"
	fi
	mapfile -t files < <(listed)
	if ((status == 0)); then
		completed=(--completed)
	fi
	checks rust-core "$metadata" "$(native "$logs/core.jsonl")" "${completed[@]}" "${files[@]}" || status=1
	if grep -q 'could not compile' <<<"$output"; then
		echo "uses std: $(grep -oE 'could not compile `[^`]+`' <<<"$output" |
			cut -d'`' -f2 | sort -u | paste -sd ' ' -)"
	fi
	return "$status"
}

api() {
	local library status=0 documented=() completed=()
	for library in "${libraries[@]}"; do
		if "${cargo[@]}" rustdoc -q --lib -p "$library" -- -Zunstable-options \
			--output-format json --document-hidden-items; then
			documented+=("$library")
		else
			echo "error: could not document \`$library\`"
			status=1
		fi
	done
	if ((${#documented[@]} > 0)); then
		if ((status == 0)); then
			completed=(--completed)
		fi
		checks rust-api "$metadata" "${completed[@]}" "${documented[@]}" || status=1
	fi
	return "$status"
}

issues() {
	local found
	found=$(summed issues "$1")
	echo "${found:-$(ending "$1")}"
}

measure_decisions() {
	local roots=()
	checks rust-roots "$metadata" >"$logs/rust-roots.json" &&
		checks shell-fields paths "$(native "$logs/rust-roots.json")" >"$logs/rust-roots.fields" ||
		return
	mapfile -d '' -t roots <"$logs/rust-roots.fields" || return
	rust-decisions "${roots[@]}"
}

measure_inputs_unchanged() {
	[ -z "$measure_in_worktree" ] && return 0
	[ "$standards_tree" = "$measure_standards" ] &&
		cmp -s "$logs/measure-listing" "$logs/listing" &&
		listing "$logs/measure-listing-now" &&
		cmp -s "$logs/measure-listing" "$logs/measure-listing-now" &&
		[ "$(tree_of "$home")" = "$measure_standards" ] &&
		return 0
	echo "error: measurement inputs changed since the check began; rerun the check" >&2
	return 1
}

decision_check() {
	local check=$1 status=0 records=$logs/decisions.jsonl
	shift
	measure_inputs_unchanged || return
	if [ -n "$measure_in_worktree" ]; then
		cached_output "$records" measure_decisions || return
	else
		measure_decisions >"$records" || return
	fi
	checks "$check" "$metadata" "$(native "$records")" "$@" >"$logs/$check.verdict" 2>&1 || status=$?
	measure_inputs_unchanged || return
	if [ "$check" = rust-shell ] && [ -f "$logs/shell-files-pending.json" ]; then
		mv "$logs/shell-files-pending.json" "$logs/shell-files.json" || return
	fi
	cat "$logs/$check.verdict"
	return "$status"
}

shell() {
	rm -f "$logs/shell-files-pending.json" || return
	decision_check rust-shell "$(native "$logs/shell-files-pending.json")"
}

# The shell's share of the project's decisions, a unit of the whole project
# since a change to any package moves it.
shell_share() {
	decision_check rust-shell-share
}

# nextest builds the workspace's tests and runs the unproven packages'.
run_tests() {
	local expression= package
	for package in "${selected[@]}"; do
		expression+="${expression:+ | }package(=$package)"
	done
	if [ ! -s "$logs/nextest.toml" ]; then
		"${cargo[@]}" "${tests[@]}" --workspace ${expression:+-E "$expression"} "${test_options[@]}"
		return
	fi
	"${cargo[@]}" "${tests[@]}" --workspace ${expression:+-E "$expression"} "${test_options[@]}" \
		2>&1 | tee "$logs/nextest-run.log" || return
	flaky_exceptions
}

flaky_exceptions() {
	local glob report reports=()
	checks globs flaky >"$logs/flaky-globs.json" &&
		checks shell-fields paths "$(native "$logs/flaky-globs.json")" >"$logs/flaky-globs.fields" ||
		return
	local -A seen=()
	while IFS= read -r -d '' glob; do
		[ -z "${seen[$glob]:-}" ] || continue
		seen[$glob]=1
		report="$logs/flaky-${#reports[@]}.json"
		"${cargo[@]}" nextest list --workspace --run-ignored all --ignore-default-filter \
			"${nextest_config[@]}" --message-format json -E "test(#$glob)" >"$report" || return
		reports+=("$glob" "$(native "$report")")
	done <"$logs/flaky-globs.fields"
	checks rust-flaky "$(native "$logs/nextest-run.log")" "${reports[@]}"
}

run_mutation() {
	local status=0 directory
	checks globs mutation >"$logs/mutation-globs.json" || return
	if [ "$(cat "$logs/mutation-globs.json")" = '[]' ]; then
		PROPTEST_CASES=32 "${cargo[@]}" mutants "${mutation[@]}"
		return
	fi
	directory=$(mktemp -d "$logs/mutation.XXXXXX") || return
	PROPTEST_CASES=32 "${cargo[@]}" mutants "${mutation[@]}" \
		--output "$(native "$directory")" || status=$?
	case $status in
		0 | 2 | 3) ;;
		*) return "$status" ;;
	esac
	"${cargo[@]}" mutants --workspace --no-config --list --json >"$directory/eligible.json" || return
	checks rust-mutation "$(native "$directory/mutants.out/mutants.json")" \
		"$(native "$directory/mutants.out/outcomes.json")" "--eligible=$(native "$directory/eligible.json")" \
		"${shell_mutation_exclusions[@]}"
}

slowest_tests() {
	plain "$1" |
		sed -nE '/^ *Summary \[/,$d; s/^ *(TRY [0-9]+ )?(PASS|LEAK|TIMEOUT-PASS) +\[ *([0-9]+\.[0-9]+s)\] +(\( *[0-9]+\/[0-9]+\) +)?(.+)$/\3 \5/p' |
		slowest_ten
}

tested() {
	local counts flaky stale slowest=
	if [ "$outcome" != FAIL ]; then
		slowest=$(slowest_tests "$1")
	fi
	counts=$(plain "$1" | grep -E '^ *Summary \[' | tail -1 |
		grep -oE '[0-9]+ (passed|failed|flaky|timed out)' | paste -sd ',' - | sed 's/,/, /g')
	flaky=$(plain "$1" | sed -nE 's/^ *FLAKY [0-9]+\/[0-9]+ \[[^]]*\] +//p' | sort -u | paste -sd ',' - | sed 's/,/, /g')
	stale=$(last '^Found [0-9]+ issues' "$1")
	echo "${counts:-$(summed 'passed|failed' "$1")}${flaky:+ ($flaky)}${slowest:+; slowest tests: $slowest}${stale:+; $stale}"
}

exceptions_unit
workflows_unit
docs_unit doc-links
docs_unit glossary
mode_unit
unit format "count '^Diff in' differences" "${cargo[@]}" fmt --check "${format[@]}"
batch lint "last '[0-9]+ previous errors?|Finished'" lint "${members[@]}"
if ((listed != 0)); then
	reported failing core "${layering:-cargo metadata failed}"
	reported skipped api "no libraries, as cargo metadata failed" "make cargo metadata pass"
elif ((${#libraries[@]} == 0)); then
	reported line core ok "no libraries"
	reported line api ok "no libraries"
else
	batch core ending core "${libraries[@]}"
	batch api issues api "${libraries[@]}"
fi
tools_of[shell]=rust-decisions
tools_of[shell-share]=rust-decisions
batch shell "last 'Found [0-9]+ issues|shell makes .*|no shell'" shell "${members[@]}"
unit shell-share "last 'Found [0-9]+ issues|shell makes .*|no shell'" shell_share
tools_of[$test_check]=cargo-nextest
if at_least step; then
	batch "$test_check" tested run_tests "${members[@]}"
fi
if full; then
	if find . -path ./target -prune -o -name lib.rs -path '*/src/*' -print | grep -q .; then
		unit doctest "summed 'passed|failed'" "${cargo[@]}" test --doc --quiet
	fi
	if chosen mutation && ! dry && [ ! -f "$logs/shell-files.json" ] && command -v rust-decisions >/dev/null; then
		shell >/dev/null 2>&1
	fi
	shell_mutation_exclusions=()
	if [ -f "$logs/shell-files.json" ]; then
		if checks shell-fields paths "$(native "$logs/shell-files.json")" >"$logs/shell-files.fields"; then
			while IFS= read -r -d '' file; do
				mutation+=(--exclude "$file")
				shell_mutation_exclusions+=("$file")
			done <"$logs/shell-files.fields"
		else
			failing mutation "could not read the shell files"
			finish
			exit "$?"
		fi
	fi
	# The mutants' tests run under nextest, as the test unit's do.
	tools_of[mutation]="cargo-mutants cargo-nextest"
	tools_of[unused-dependencies]=cargo-machete
	unit mutation "last 'Found [0-9]+ issues|[0-9]+ mutants? tested.*|No mutants found.*'" run_mutation
	unit unused-dependencies "last '(didn.t find any|found the following) unused dependencies'" cargo machete
fi
scan_units rust rs

finish
