home=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
failed=()
tier=commit
project=.
lookup=1
verify=
verify_plan=
verify_error=
verified=
plan_fields=()
affected=
picked=
only_suite=
picked_suites=
outcome=
suffix=
keyed=
wrote=
standards_tree=
duplication_base=
duplication_commit=
unit_arguments=()
members=()
selected=()
tracked=()
suite_names=()
suite_commands=()
declare -A keys=() recorded=() affected_packages=()
# The tool a unit needs to run, where its command is a function of the
# script; any other unit needs its command.
declare -A tools_of=()

native() {
	if command -v cygpath >/dev/null; then cygpath -m "$1"; else echo "$1"; fi
}

# Listing the affected packages, which alone go to stdout, the lines go to
# stderr.
line() {
	if [ -n "$affected" ]; then
		printf '%-20s %-5s %s\n' "$1" "$2" "$3" | tee -a "$logs/summary.txt" >&2
	else
		printf '%-20s %-5s %s\n' "$1" "$2" "$3" | tee -a "$logs/summary.txt"
	fi
}

failing() {
	verify_error=1
	line "$1" FAIL "$2"
	failed+=("$1")
}

reported() {
	! chosen "$2" || "$@"
}

plain() {
	sed 's/\x1b\[[0-9;]*m//g' "$1"
}

last() {
	plain "$2" | grep -oE "$1" | tail -1
}

ending() {
	plain "$1" | grep . | tail -1
}

count() {
	echo "$(plain "$3" | grep -cE "$1") $2"
}

joined() {
	plain "$2" | grep -oE "$1" | sed 's/^Found //' | paste -sd ',' - | sed 's/,/, /g'
}

summed() {
	plain "$2" | grep -oE "[0-9]+ ($1)" |
		awk '{ n[$2] += $1 } END { for (k in n) { printf "%s%d %s", s, n[k], k; s = ", " } }'
}

slowest_ten() {
	LC_ALL=C sort -nr -k1,1 |
		awk 'NR <= 10 { printf "%s%s", (NR == 1 ? "" : ", "), $0 }
		     END { if (NR) print "" }'
}

totals() {
	plain "$1" | awk '/^Total/ { printf "%s files, %s code, %s comments, %s complexity", $2, $6, $5, $7 }'
}

in_ci() {
	[ -n "${CI:-}" ] && [ "$CI" != false ]
}

# A unit that can't run, such as one whose tool isn't installed, is skipped,
# naming what's wrong second and the fix third; in CI it fails, so CI passes
# no tree with a unit it didn't run.
skipped() {
	if in_ci; then
		failing "$1" "$2; fix: $3 in CI, which runs every unit"
	else
		line "$1" skip "$2; fix: $3, or leave the unit to CI, which runs every unit"
	fi
}

# Whether the run runs nothing: it verifies or lists the affected packages.
dry() {
	[ -n "$verify$affected" ]
}

# Whether the unit named second can run its tool, skipping it if not. A dry
# run runs no tool, so needs none.
needs() {
	if dry || command -v "$1" >/dev/null; then
		return 0
	fi
	skipped "$2" "$1 not installed" "install $1"
	return 1
}

# A step passes as flaky when a test listed as flaky failed and passed on
# its retry; nextest marks each such test FLAKY. Its result is left in
# `outcome`, and `suffix`, when set, is added to its summary.
step() {
	local name=$1 summary=$2 log
	shift 2
	if ! needs "${tools_of[$name]:-$1}" "$name"; then
		outcome=skip
		return
	fi
	log="$logs/$name.log"
	outcome=ok
	("$@") >"$log" 2>&1 || {
		outcome=FAIL
		failed+=("$name")
	}
	if [ "$outcome" = ok ] && plain "$log" | grep -qE '^ *FLAKY '; then
		outcome=flaky
	fi
	line "$name" "$outcome" "$(eval "$summary \"\$log\"")${suffix:+; $suffix}"
	suffix=
}

cached_output() {
	local path=$1 result
	shift
	if [ ! -f "$path.status" ]; then
		"$@" >"$path" 2>"$path.stderr"
		printf '%s\n' "$?" >"$path.status"
	fi
	read -r result <"$path.status" || return 1
	cat "$path.stderr" >&2
	if ((result != 0)); then
		cat "$path" >&2
	fi
	return "$result"
}

checks() {
	UV_PROJECT_ENVIRONMENT=$(native "$home/checks/.venv-$(uname -s | cut -d_ -f1)") \
		uv run --frozen -q --project "$(native "$home/checks")" python -I -m checks "$@"
}

# Prints the first of the files that exists.
existing() {
	local file
	for file; do
		if [ -e "$file" ]; then
			echo "$file"
			return 0
		fi
	done
	return 1
}

plan_result() {
	local status=2 payload
	if [ -n "$verified" ] && [ -z "$verify_error" ]; then
		status=0
		((${#failed[@]} == 0)) || status=1
	fi
	if payload=$({
		if ((${#plan_fields[@]})); then printf '%s\0' "${plan_fields[@]}"; fi
	} | checks verify-plan emit "$status"); then
		printf '%s\n' "$payload" >&"$plan_output"
	else
		echo "could not write verification plan: $payload" >&2
		status=2
	fi
	exit "$status"
}

arguments() {
	local option
	for option; do
		[[ $option == --verify-plan ]] || continue
		exec {plan_output}>&1 >&2
		trap plan_result EXIT
		break
	done
	while (($# > 0)); do
		case $1 in
		commit | step | release) tier=$1 ;;
		--no-cache) lookup= ;;
		--verify) verify=1 ;;
		--verify-plan) verify=1; verify_plan=1 ;;
		--affected) affected=1 ;;
		--checks=*) picked=",${1#--checks=}," ;;
		--suite=*) only_suite=${1#--suite=} ;;
		--suites=*) picked_suites=",${1#--suites=}," ;;
		--duplication-base=*)
			duplication_base=${1#--duplication-base=}
			if [ -z "$duplication_base" ]; then
				echo "--duplication-base needs a git revision" >&2
				exit 2
			fi
			;;
		-*)
			echo "unknown option $1; use [commit|step|release] [--no-cache|--verify|--verify-plan|--affected] [--checks=NAME,...] [--suite=NAME|--suites=NAME,...] [--duplication-base=REV] [project]" >&2
			exit 2
			;;
		*) project=$1 ;;
		esac
		shift
	done
	if [ -n "$verify" ] && [ -z "$lookup" ]; then
		echo "--verify reads the recorded passes, which --no-cache ignores" >&2
		exit 2
	fi
	if [ -n "$verify" ] && [ -n "$affected" ]; then
		echo "--verify and --affected are two dry runs; pick one" >&2
		exit 2
	fi
	if at_least step && ! dry && ! in_ci && [ "${STANDARDS_LOCAL_TIERS:-}" != 1 ]; then
		echo "$tier runs only in CI; fix: set STANDARDS_LOCAL_TIERS=1 on a machine the owner allows" >&2
		exit 2
	fi
}

chosen() {
	[ -z "$picked" ] || [[ $picked == *",$1,"* ]]
}

at_least() {
	local order=" commit step release "
	local mine=${order%% "$tier" *} wanted=${order%% "$1" *}
	((${#mine} >= ${#wanted}))
}

full() {
	at_least release
}

cache_root() {
	if [ -n "${STANDARDS_CACHE:-}" ]; then
		echo "$STANDARDS_CACHE"
	elif [ -n "${LOCALAPPDATA:-}" ] && command -v cygpath >/dev/null; then
		echo "$(cygpath -u "$LOCALAPPDATA")/standards"
	else
		echo "${XDG_CACHE_HOME:-$HOME/.cache}/standards"
	fi
}

staged() (
	local directory=$1 real kept work index
	local refresh=(git -C "$directory" add -A -- .)
	local ignored=(ls-files --cached --ignored --exclude-standard -z -- .)
	shift
	real=$(git -C "$directory" rev-parse --path-format=absolute --git-path index 2>/dev/null) || return
	kept="$(cache_root)/index/$(printf '%s' "$real" | sha256sum | cut -c1-32)"
	mkdir -p "${kept%/*}" || return
	work=$(mktemp -d "$kept.XXXXXX") || return
	trap 'rm -rf "$work"' EXIT
	git -C "$directory" "${ignored[@]}" >"$work/tracked" || return
	index="$work/index"
	export GIT_INDEX_FILE
	GIT_INDEX_FILE=$(native "$index") || return
	if ! { cp "$kept" "$index" 2>/dev/null &&
		git -C "$directory" "${ignored[@]}" >"$work/cached" &&
		cmp -s "$work/tracked" "$work/cached" &&
		"${refresh[@]}" >/dev/null 2>&1; }; then
		rm -f "$index" || return
		if [ -f "$real" ]; then cp "$real" "$index" || return; fi
		"${refresh[@]}" >/dev/null || return
	fi
	git -C "$directory" "$@" || return
	if [ -f "$index" ]; then mv -f "$index" "$kept"; fi
)

tree_of() {
	local prefix
	prefix=$(git -C "$1" rev-parse --show-prefix 2>/dev/null) || return
	staged "$1" write-tree ${prefix:+"--prefix=$prefix"}
}

listing() {
	staged . ls-files -s -z -- . >"$1"
}

listed() {
	local entry path pattern
	while IFS= read -r -d '' entry; do
		path=${entry#*$'\t'}
		for pattern in "${@:-*}"; do
			case $path in
			$pattern)
				echo "$path"
				break
				;;
			esac
		done
	done <"$logs/listing"
}

workflow_globs=('.github/workflows/*.yml' '.github/workflows/*.yaml')
workflow_files=()
declare -A pins=()
while IFS='=' read -r name value; do
	[[ $name =~ ^[A-Z_]+$ ]] && pins[$name]=$value
done <"$home/tools.env"
# uv runs every Python of the checks, the standards' and a project's, at the
# pin, whatever python3 is on PATH.
export UV_PYTHON=${pins[PYTHON]}

# Fails fast when an installed tool isn't at its version in tools.env, naming
# the command that installs it there, with {} for the version. A tool that
# isn't installed is left to its step.
pinned() {
	local name=$1 probe=$2 install=$3 found pin
	shift 3
	command -v "$probe" >/dev/null || return 0
	pin=${pins[$name]}
	found=$("$@" 2>&1 | head -1)
	[[ " $found " =~ [^0-9.]${pin//./\.}[^0-9.] ]] && return 0
	echo "$found is not $name=$pin from $(native "$home/tools.env"); install it with: ${install//\{\}/$pin}" >&2
	exit 2
}

begin() {
	if [ -n "$duplication_base" ] &&
		! duplication_commit=$(git rev-parse --verify --end-of-options "$duplication_base^{commit}" 2>/dev/null); then
		echo "--duplication-base cannot resolve $duplication_base to a git commit" >&2
		exit 2
	fi
	language=$1
	logs=$(mktemp -d)
	pinned UV uv "uv self update {}" uv --version
	pinned PYTHON uv "uv python install {}" uv run --no-project -q python -V
	if [ -n "$verify_plan" ]; then
		checks notes fetch --if-present || { echo "could not fetch recorded passes" >&2; exit 2; }
	else
		checks notes fetch
	fi
	[ -n "$lookup" ] || return 0
	local key passes options=()
	if [ -n "$verify_plan" ]; then options+=(--strict); fi
	passes=$(checks notes lookup "${options[@]}") || {
		[ -z "$verify_plan" ] || { echo "could not read recorded passes" >&2; exit 2; }
	}
	while read -r key; do
		[ -z "$key" ] || recorded[$key]=1
	done <<<"$passes"
}

# Keys each unit of the run, a check over a scope: the project (`.`), a
# package, or a suite. `checks units` derives the keys from the project's
# files, the standards' tree, the pins of tools.env and the arguments, such
# as the toolchain, and lists the workspace's packages and the tier's
# suites. Out of git, every unit runs and none is recorded.
units() {
	local argument name names=() known=,
	unit_arguments=("$@" --project=workflows,doc-links,glossary,mode "--paths=workflows=.github/**,exceptions.toml"
		--paths=mode=exceptions.toml
		"--tool=workflows=${pins[ACTIONLINT]},${pins[SHELLCHECK]}")
	for argument in "${unit_arguments[@]}"; do
		case $argument in
		--project=* | --package=*) known+="${argument#*=}," ;;
		esac
	done
	[ -z "$picked" ] || IFS=, read -r -a names <<<"${picked:1:-1}"
	for name in "${names[@]}"; do
		if [[ $known != *",$name,"* ]]; then
			echo "--checks names $name, which is no check of $language; use one of ${known:1:-1}" >&2
			exit 2
		fi
	done
	rekey initial
}

unit_input_key() {
	return 0
}

unit_key_option() {
	return 0
}

unit_source_available() {
	return 1
}

unit_source_proof() {
	return 1
}

# Takes every unit's key afresh from the project as it is now.
rekey() {
	local index problem status=0 initial=${1:-} links_key
	local -a check_names=() scopes=() unit_keys=() problems=() links_args=() mode_args=()
	keyed=1
	keys=()
	standards_tree=$(tree_of "$home") && listing "$logs/listing" || {
		keyed=
		: >"$logs/listing"
	}
	if ! input_key=$(unit_input_key); then
		failing units "could not fingerprint generated inputs; fix: regenerate the inputs"
		keyed=
		return 1
	fi
	if ! key_option=$(unit_key_option); then
		failing units "could not fingerprint the check configuration"
		keyed=
		return 1
	fi
	doc_links_index=
	doc_links_prefix=
	doc_links_root="$PWD"
	if { chosen doc-links || chosen glossary; } &&
		doc_links_prefix=$(git rev-parse --show-prefix 2>/dev/null); then
		if [ -n "$keyed" ] && [ -z "$doc_links_prefix" ]; then
			doc_links_index="$logs/listing"
		else
			doc_links_root=$(git rev-parse --show-toplevel)
			doc_links_index="$logs/doc-links-listing"
			if doc_links_listing "$doc_links_index"; then
				read -r links_key _ < <(sha256sum <"$doc_links_index")
				links_args=("--tool=doc-links=$doc_links_prefix:$links_key" "--tool=glossary=$doc_links_prefix:$links_key")
			else
				local check
				for check in doc-links glossary; do
					if chosen "$check"; then
						failing "$check" "could not list the files of the Git worktree"
					fi
				done
				doc_links_index=
			fi
		fi
	fi
	mode_root=
	mode_key=
	if chosen mode && mode_root=$(git rev-parse --show-toplevel 2>/dev/null); then
		if mode_key=$(mode_snapshot "$logs/mode" "$doc_links_index"); then
			mode_args=("--tool=mode=$mode_key")
		else
			failing mode "could not list the files of the Git worktree and index"
		fi
	fi
	checks units "$language" "$tier" "$(native "$logs/listing")" \
		"--standards=$standards_tree" "--pins=$(native "$home/tools.env")" "--input-key=$input_key" \
		"${unit_arguments[@]}" ${key_option:+"$key_option"} "${links_args[@]}" "${mode_args[@]}" >"$logs/units.json" 2>"$logs/units.log" || status=$?
	if ((status > 1)) || ! checks shell-project units "$(native "$logs/units.json")" \
		"$(native "$logs/units")" 2>>"$logs/units.log"; then
		failing units "the units check failed; fix: read $(native "$logs/units.log")"
		keyed=
		return 1
	fi
	mapfile -d '' -t check_names <"$logs/units/checks"
	mapfile -d '' -t scopes <"$logs/units/scopes"
	mapfile -d '' -t unit_keys <"$logs/units/keys"
	for index in "${!check_names[@]}"; do
		keys["${check_names[index]} ${scopes[index]}"]=${unit_keys[index]}
	done
	mapfile -d '' -t members <"$logs/units/packages"
	if [ -n "$initial" ]; then
		mapfile -d '' -t suite_names <"$logs/units/suite-names"
		mapfile -d '' -t suite_commands <"$logs/units/suite-commands"
		mapfile -d '' -t problems <"$logs/units/problems"
		for problem in "${problems[@]}"; do
			failing suites "$problem"
		done
	fi
}

known() {
	[ -n "$lookup" ] && [ -n "$keyed" ] || return 1
	[ -n "${recorded[${keys["$1 $2"]:-none}]:-}" ] ||
		{ [ "$2" = . ] && [ -n "${recorded[${keys["$1 @sources"]:-none}]:-}" ] &&
			unit_source_available; }
}

# Verifying, fails the unit named second for each of the check's scopes,
# which have no recorded pass, naming the key, and is true; it runs nothing.
unproven() {
	local check=$1 name=$2 scope key kind=check
	shift 2
	[ -n "$verify" ] || return 1
	(($# > 0)) || return 0
	[ "$check" != suite ] || kind=suite
	for scope; do
		key=${keys["$check $scope"]:-}
		if [ -n "$verify_plan" ]; then
			[ -n "$key" ] || failing "$name" "could not determine the key of $scope"
			plan_fields+=("$kind" "$scope" "$name" "${key:--}")
		fi
		line "$name" FAIL "no recorded pass of $scope under ${key:-no key}"
	done
	failed+=("$name")
}

# Records passes of a check's scopes under their keys. If the
# project or the standards changed while it ran, the keys are taken afresh,
# and only scopes whose key still matches are recorded.
remember() {
	local check=$1 scope key mode_now current_input current_option source_before source_now
	local -a passes=()
	shift
	[ -n "$keyed" ] && (($# > 0)) || return 0
	local -A before=()
	source_before=${keys["$check @sources"]:-}
	for scope; do
		before[$scope]=${keys["$check $scope"]:-}
	done
	if ! current_input=$(unit_input_key); then
		failing units "could not fingerprint generated inputs; fix: regenerate the inputs"
		keyed=
		return 1
	fi
	if ! current_option=$(unit_key_option); then
		failing units "could not fingerprint the check configuration"
		keyed=
		return 1
	fi
	if [ "$current_input" != "$input_key" ] || [ "$current_option" != "$key_option" ] ||
		! listing "$logs/listing-now" || ! cmp -s "$logs/listing" "$logs/listing-now" ||
		[ "$(tree_of "$home")" != "$standards_tree" ]; then
		rekey
	fi
	if { [ "$check" = doc-links ] || [ "$check" = glossary ]; } &&
		[ -n "$doc_links_prefix" ] &&
		{ ! doc_links_listing "$logs/doc-links-listing-now" ||
			! cmp -s "$doc_links_index" "$logs/doc-links-listing-now"; }; then
		rekey
	fi
	if [ "$check" = mode ] &&
		{ ! mode_now=$(mode_snapshot "$logs/mode-now") ||
			[ "$mode_key" != "$mode_now" ]; }; then
		rekey
	fi
	for scope; do
		key=${keys["$check $scope"]:-}
		[ -n "$key" ] && [ "$key" = "${before[$scope]}" ] || continue
		passes+=("$key" "$language $check $scope")
		source_now=${keys["$check @sources"]:-}
		if [ "$scope" = . ] && [ -n "$source_now" ] &&
			[ "$source_now" = "$source_before" ] && unit_source_proof; then
			passes+=("$source_now" "$language $check @sources")
		fi
	done
	((${#passes[@]} > 0)) || return 0
	while read -r key; do
		recorded[$key]=1
		wrote=1
	done < <(checks notes record "${passes[@]}")
}

# A check of the whole project.
unit() {
	[ -z "$affected" ] && chosen "$1" || return 0
	if known "$1" .; then
		line "$1" ok "passed (recorded)"
		return
	fi
	unproven "$1" "$1" . && return
	step "$@"
	case $outcome in
	ok | flaky) remember "$1" . ;;
	esac
}

# A check of packages, run once over the workspace by the function named
# third when any package's pass isn't recorded; those packages are in
# `selected`. `checks passed` credits each failure in its log to a package,
# and the unrecorded packages without one are recorded. Listing the
# affected packages, they are noted and nothing runs.
batch() {
	local check=$1 summary=$2 run=$3 scope
	local -a passing
	shift 3
	selected=()
	chosen "$check" || return 0
	for scope; do
		known "$check" "$scope" || selected+=("$scope")
	done
	if [ -n "$affected" ]; then
		for scope in "${selected[@]}"; do
			affected_packages[$scope]=1
		done
		return
	fi
	if (($# > 0)) && ((${#selected[@]} == 0)); then
		line "$check" ok "passed (recorded): $# packages"
		return
	fi
	if ((${#selected[@]} < $#)); then
		suffix="unproven ${selected[*]}; $(($# - ${#selected[@]})) passed (recorded)"
	fi
	unproven "$check" "$check" "${selected[@]}" && return
	step "$check" "$summary" "$run"
	case $outcome in
	ok | flaky) remember "$check" "${selected[@]}" ;;
	FAIL)
		[ -f "$logs/metadata.json" ] || return 0
		mapfile -t passing < <(checks passed "$check" 1 "$(native "$logs/$check.log")" \
			"$(native "$logs/metadata.json")" "--artifacts=$(native "$logs/$check.jsonl")" \
			"${selected[@]}")
		remember "$check" "${passing[@]}"
		;;
	esac
}

# A suite runs its arguments, which `checks units` gives with tabs between
# them and each $NAME of its tools replaced by that pin. It runs with the
# pins of tools.env in its environment and the pinned Python first on PATH,
# so its python3 is the one its key names.
suites() {
	local index name pin words python found= environment=()
	for pin in "${!pins[@]}"; do
		environment+=("$pin=${pins[$pin]}")
	done
	if python=$(readlink -f "$(uv python find --no-project "$UV_PYTHON" 2>/dev/null)") && [ -n "$python" ]; then
		local -x PATH="${python%/*}:$PATH"
	fi
	for index in "${!suite_names[@]}"; do
		name=${suite_names[index]}
		[ -z "$picked_suites" ] || [[ $picked_suites == *",$name,"* ]] || continue
		[ -z "$only_suite" ] || [ "$name" = "$only_suite" ] || continue
		found=1
		if known suite "$name"; then
			line "$name" ok "passed (recorded)"
			continue
		fi
		if [ -n "$affected" ]; then
			echo "$name"
			continue
		fi
		unproven suite "$name" "$name" && continue
		IFS=$'\t' read -r -a words <<<"${suite_commands[index]}"
		needs "${words[0]}" "$name" || continue
		step "$name" ending env "${environment[@]}" "${words[@]}"
		case $outcome in
		ok | flaky) remember suite "$name" ;;
		esac
	done
	if [ -n "$only_suite" ] && [ -z "$found" ]; then
		failing suites "no suite $only_suite at $tier; fix: name a suite of checks.toml that $tier runs"
	fi
}

scan_versions() {
	if [ -n "$duplication_commit" ] || full; then
		versions+=("--tool=duplication=${pins[JSCPD]}${duplication_commit:+ $duplication_commit}")
	fi
	if full; then
		pinned SCC scc "go install github.com/boyter/scc/v4@v{}" scc --version
		versions+=("--tool=volume=${pins[SCC]}")
	fi
}

policy() {
	local files=("${tracked[@]}") ignored
	((${#files[@]} > 0)) || mapfile -t files < <(listed)
	mapfile -t ignored < <(git ls-files -ci --exclude-standard)
	checks policy "$language" "$(native "$home")" "$@" \
		"${ignored[@]/#/--ignored=}" "${files[@]}"
}

# The exceptions unit runs policy, or the language's command named first,
# which runs policy with the options it needs.
exceptions_unit() {
	unit exceptions "last 'Found [0-9]+ issues|All checks passed'" "${1:-policy}"
}

fetched() {
	uvx -q --from "$1-py==$2" "$1" --version >/dev/null 2>&1 && return
	echo "$1 $2 not fetched from https://pypi.org/project/$1-py/$2/"
	return 1
}

actionlint_run() {
	local status=0
	fetched actionlint "${pins[ACTIONLINT]}" && fetched shellcheck "${pins[SHELLCHECK]}" || return
	: >"$logs/actionlint.yaml"
	uvx -q --from "actionlint-py==${pins[ACTIONLINT]}" --with "shellcheck-py==${pins[SHELLCHECK]}" \
		actionlint -config-file "$(native "$logs/actionlint.yaml")" -shellcheck=shellcheck -pyflakes= \
		-format '{{range $err := .}}{{json $err}}\n{{end}}' \
		"${workflow_files[@]}" >"$logs/actionlint.jsonl" || status=$?
	((status <= 1)) || return "$status"
	if ((status == 1)) && [ ! -s "$logs/actionlint.jsonl" ]; then
		return "$status"
	fi
	checks workflows <"$logs/actionlint.jsonl"
}

doc_links_listing() {
	staged "$doc_links_root" ls-files -s -z -- . >"$1"
}

docs_run() (
	cd "$doc_links_root" || return
	checks "$1" "$(native "$doc_links_index")" "$doc_links_prefix"
)

docs_unit() {
	local check=$1
	chosen "$check" || return 0
	if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
		reported line "$check" skip "no Git worktree"
		return
	fi
	[ -f "$doc_links_index" ] || return 0
	unit "$check" "last 'Found [0-9]+ issues|All checks passed'" docs_run "$check"
}

mode_snapshot() (
	local snapshot=$1 shared=${2:-} exceptions=missing
	cd "$mode_root" || return
	git ls-files -s -z -- . >"$snapshot.index" || return
	: >"$snapshot.worktree" || return
	if [ "$(git config --type=bool --get core.fileMode)" != false ]; then
		if [ -n "$shared" ]; then
			cp "$shared" "$snapshot.worktree" || return
		else
			staged . ls-files -s -z -- . >"$snapshot.worktree" || return
		fi
	fi
	if [ -f exceptions.toml ]; then
		exceptions=$(git hash-object --no-filters exceptions.toml) || return
	fi
	local index worktree
	read -r index _ < <(sha256sum <"$snapshot.index")
	read -r worktree _ < <(sha256sum <"$snapshot.worktree")
	printf '%s:%s:%s\n' "$index" "$worktree" "$exceptions"
)

mode_scan() {
	local output=$1 status=0
	shift
	"$@" grep --cached --no-full-name --no-recurse-submodules --no-color -G -z -n -o -m1 --text -e '^#!/' -- . >"$output" || status=$?
	((status <= 1))
}

mode_run() (
	cd "$mode_root" || return
	mode_scan "$logs/mode.index-shebangs" git || return
	: >"$logs/mode.worktree-shebangs" || return
	if [ -s "$logs/mode.worktree" ]; then
		mode_scan "$logs/mode.worktree-shebangs" staged . || return
	fi
	checks mode "$(native "$logs/mode.index")" "$(native "$logs/mode.index-shebangs")" \
		"$(native "$logs/mode.worktree")" "$(native "$logs/mode.worktree-shebangs")"
)

mode_unit() {
	chosen mode || return 0
	if [ -z "$mode_root" ]; then
		reported line mode skip "no Git worktree"
		return
	fi
	[ -n "$mode_key" ] || return 0
	unit mode "last 'Found [0-9]+ issues|All checks passed'" mode_run
}

workflows_unit() {
	mapfile -t workflow_files < <(listed "${workflow_globs[@]}")
	if ((${#workflow_files[@]} == 0)); then
		reported line workflows skip "no workflows in .github/workflows"
		return
	fi
	unit workflows "last 'Found [0-9]+ issues|All checks passed|[a-z]+ [0-9.]+ not fetched from .*'" \
		actionlint_run
}

scan_units() {
	local -a detector=(npx -y "jscpd@${pins[JSCPD]}" --config "$(native "$home/jscpd.json")" --format "$1")
	if [ -n "$duplication_commit" ]; then
		unit duplication "last 'Found [0-9]+ clones( \([0-9]+ new\))?'" \
			"${detector[@]}" --baseline-from-ref "$duplication_commit" --fail-on-new-clones=0 --no-tips .
	elif full; then
		unit duplication "last '[0-9]+ exact clones with [^ ]+ duplicated lines'" "${detector[@]}" --silent .
	fi
	if full; then
		unit volume totals scc --exclude-dir .git,mutants,mutants.out,mutants.out.old,.stryker-tmp \
			--include-ext "$2" --no-cocomo .
	fi
}

# Prints the packages, in the workspace's order, that a package check of the
# run would check: those without a recorded pass, which a change to one or
# to a dependency of one leaves.
list_affected() {
	local member
	for member in "${members[@]}"; do
		[ -z "${affected_packages[$member]:-}" ] || echo "$member"
	done
}

finish() {
	[ -z "$affected" ] || list_affected
	suites
	if [ -n "$wrote" ] && ! checks notes push; then
		line notes - "passes not pushed to origin"
	fi
	[ -n "$affected" ] || echo "tier: $tier, logs: $(native "$logs")"
	verified=1
	((${#failed[@]} == 0))
}
