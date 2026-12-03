#!/usr/bin/env bash
set -uo pipefail

standards=$(cd "$(dirname "$0")" && pwd)
source "$standards/../lib.sh"
arguments "$@"
cd "$project" || exit 2
begin typescript

own=
if [ "$(pwd -P)" = "$(cd "$standards" && pwd -P)" ]; then
	own=1
fi
pinned NODE node "nvm install {}, or another way to put Node {} on PATH" node --version
# Node is the toolchain of the keys, as cargo is Rust's: the source units
# take their host from it, so verifying without it would miss the passes a
# machine with it recorded.
if [ -n "$verify" ] && ! command -v node >/dev/null; then
	echo "node not installed; fix: ${install_of[node]} before verifying" >&2
	exit 2
fi
pinned TS_MEASURE typescript-measure \
	"npm ci --prefix $(native "$standards/measure") && npm install -g $(native "$standards/measure")" \
	typescript-measure --version

versions=(
	"--tool=format=${pins[OXFMT]}"
	"--tool=lint=${pins[OXLINT]},${pins[OXLINT_TSGOLINT]},${pins[CLOUDFLARE_OXLINT_CONFIG]},${pins[TYPESCRIPT]},${pins[EFFECT_TSGO]}"
	"--tool=types=${pins[TYPESCRIPT]},${pins[EFFECT_TSGO]}"
	"--tool=unused=${pins[KNIP]}"
	"--tool=unused-tests=${pins[KNIP]}"
	"--tool=api=${pins[TS_MEASURE]}"
	"--tool=shell=${pins[TS_MEASURE]}"
	"--tool=shell-share=${pins[TS_MEASURE]}"
	"--tool=entry=${pins[TS_MEASURE]}"
	"--tool=test=${pins[VITEST]},${pins[EFFECT]}"
	"--tool=test-release=${pins[VITEST]},${pins[EFFECT]}"
)

installed() {
	local name=$1 package=$2 install=$3
	[ -e "node_modules/$package/package.json" ] || return 0
	pinned "$name" node "$install" \
		checks installed-version "node_modules/$package/package.json"
}
if at_least step; then
	installed VITEST vitest "npm install -D vitest@{} @vitest/coverage-v8@{}"
	if [ -e node_modules/@effect/vitest/package.json ]; then
		effect="npm install effect@{} && npm install -D @effect/vitest@{}"
		installed EFFECT effect "$effect"
		installed EFFECT @effect/vitest "$effect"
	fi
fi
if full; then
	versions+=("--tool=mutation=${pins[STRYKER]},${pins[VITEST]},${pins[EFFECT]}")
	installed STRYKER @stryker-mutator/core \
		"npm install -D @stryker-mutator/core@{} @stryker-mutator/vitest-runner@{}"
fi
if [[ -v STANDARDS_TYPESCRIPT_GENERATED ]]; then
	generated_dir=${STANDARDS_TYPESCRIPT_GENERATED%/}
	unit_input_key() {
		local entry found= fingerprint directory root
		root=$(pwd -P) && directory=$(realpath -e -- "$generated_dir") || return 1
		[ -d "$directory" ] && [ "$directory" = "$root/$generated_dir" ] || return 1
		fingerprint=$(
			find "./$generated_dir" -mindepth 1 \( -type d -o -print0 \) |
				LC_ALL=C sort -z |
				{
					while IFS= read -r -d '' entry; do
						[ -f "$entry" ] && [ ! -L "$entry" ] || exit 1
						sha256sum --zero -- "$entry" || exit 1
						found=1
					done
					[ -n "$found" ]
				} | sha256sum
		) || return 1
		printf '%s\n' "${fingerprint%% *}"
	}
fi

format_scope=()
if [ -z "$own" ]; then
	format_scope=(--typescript-format)
fi

unit_key_option() {
	local fingerprint
	local -a configs=()
	[ ! -e .oxfmtrc.json ] || configs+=(.oxfmtrc.json)
	[ ! -e .oxfmtrc.jsonc ] || configs+=(.oxfmtrc.jsonc)
	((${#configs[@]} > 0)) || return 0
	fingerprint=$(sha256sum -- "${configs[@]}" | sha256sum) || return 1
	printf '%s\n' "--format-config-key=${fingerprint%% *}"
}

source_workspace() {
	local configs
	configs=$(find . \( -name .git -o -name node_modules \) -prune -o \( -iname tsconfig.json -o -iname jsconfig.json \) -print) &&
		[ "$configs" = ./tsconfig.json ]
}

source_workspace_checked=
unit_source_available() {
	if [ -z "$source_workspace_checked" ]; then
		source_workspace_checked=no
		if source_workspace; then
			source_workspace_checked=yes
		fi
	fi
	[ "$source_workspace_checked" = yes ]
}

source_units=()
if [ -f tsconfig.json ] &&
	source_host=$(node -p 'process.platform + "-" + process.arch'); then
	source_case=sensitive
	[ ! -e TSCONFIG.JSON ] || source_case=insensitive
	source_units=(--source-candidate=api,shell,shell-share,entry
		"--source-host=$source_host:$source_case")
fi

scan_versions
# The installed Node is at its pin, or `pinned` stopped the run, so the key
# names the pin as `node --version` prints it.
units "--toolchain=v${pins[NODE]}" "${versions[@]}" \
	--project=exceptions,format,lint,types,unused,unused-tests,api,shell,shell-share,entry,test,test-release,mutation,duplication,volume \
	"${format_scope[@]}" "${source_units[@]}" || {
	finish
	exit "$?"
}

project=$(pwd)
cp "$logs/listing" "$logs/measure-listing"
measure_input_key=$input_key
measure_standards=$standards_tree

project_files() {
	local entry path pattern
	while IFS= read -r -d '' entry; do
		path=${entry#*$'\t'}
		if [ -n "$own" ]; then
			case $path in
			fixtures/* | oxlint-plugins/* | measure/*) continue ;;
			esac
		fi
		for pattern in "${@:-*}"; do
			case $path in
			$pattern)
				printf '%s\0' "$path"
				break
				;;
			esac
		done
	done <"$logs/listing"
}
if [ -n "$own" ]; then
	mapfile -d '' -t tracked < <(project_files)
fi

mapfile -d '' -t scripts < <(project_files '*.ts' '*.tsx' '*.mts' '*.cts' '*.js' '*.mjs' '*.cjs' '*.jsx')

tool_install() {
	local tool=$1 pin_key=$2 dependencies=$3 lock lock_hash
	lock="$standards/$tool-install/package-lock.json"
	lock_hash=$(sha256sum <"$lock") || return 1
	install="$(cache_root)/$tool/$pin_key-${lock_hash:0:16}"
	[ ! -d "$install" ] || return 0
	(
		local fresh move_error
		mkdir -p "${install%/*}" &&
			fresh=$(mktemp -d "$install.XXXXXX") || return 1
		trap 'rm -rf -- "$fresh"' EXIT
		printf '{"name":"standards-%s","private":true,"type":"module","dependencies":%s}\n' \
			"$tool" "$dependencies" >"$fresh/package.json" &&
			cp "$lock" "$fresh/package-lock.json" &&
			npm ci --prefix "$(native "$fresh")" --no-audit --no-fund --loglevel=error || return 1
		if ! move_error=$(mv -T -n -- "$fresh" "$install" 2>&1) && [ ! -d "$install" ]; then
			printf '%s\n' "$move_error" >&2
			return 1
		fi
	)
}

oxlint_install() {
	local dependencies
	printf -v dependencies '{"oxlint":"%s","oxlint-tsgolint":"%s","@cloudflare/oxlint-config":"%s"}' \
		"${pins[OXLINT]}" "${pins[OXLINT_TSGOLINT]}" "${pins[CLOUDFLARE_OXLINT_CONFIG]}"
	tool_install oxlint "${pins[OXLINT]}-${pins[OXLINT_TSGOLINT]}-${pins[CLOUDFLARE_OXLINT_CONFIG]}" "$dependencies"
}

oxlint_node() {
	node "$(native "$standards/oxlint-run.config.mjs")" "$(native "$run/oxlint.config.ts")" \
		"$(native "$install/node_modules/oxlint/bin/oxlint")" "$@"
}

oxlint() {
	oxlint_node "" "" "$@"
}

oxlint_prepared() {
	local generated=$1
	shift
	local virtual
	# Oxlint uses this config path to resolve project globs.
	virtual=$(native "$(pwd -P)/.standards-${run##*/}.config.mjs")
	oxlint_node "$virtual" "$(native "$generated")" --config="$virtual" "$@"
}

oxlint_type_aware() {
	local command=$1
	shift
	if [ ! -f tsconfig.json ]; then
		OXLINT_TSGOLINT_PATH=$tsgolint "$command" "$@"
		return
	fi

	local launcher=$run/tsgolint included= resolved=
	if ! unit_source_available; then
		included=$logs/compiler-files.txt
		resolved=$logs/compiler-resolved.json
		local merged
		merged=$(native "$logs/tsconfig.json")
		effect_compiler -p "$merged" --pretty false --listFilesOnly >"$included" &&
			effect_compiler -p "$merged" --pretty false --showConfig >"$resolved" || {
			cat "$included" "$resolved" 2>/dev/null
			return 1
		}
		included=$(native "$included")
		resolved=$(native "$resolved")
	fi
	if [[ $tsgolint == *.exe ]]; then
		launcher+=.cmd
		cat >"$launcher" <<'CMD'
@uv run --frozen -q --project "%STANDARDS_CHECKS_PROJECT%" python -I -m checks tsgolint-run "%STANDARDS_TSGOLINT%" "%STANDARDS_MERGED_TSCONFIG%" tsconfig.json %*
CMD
	else
		cat >"$launcher" <<'BASH'
#!/usr/bin/env bash
exec uv run --frozen -q --project "$STANDARDS_CHECKS_PROJECT" python -I -m checks \
	tsgolint-run "$STANDARDS_TSGOLINT" "$STANDARDS_MERGED_TSCONFIG" tsconfig.json "$@"
BASH
		chmod +x "$launcher" || return 1
	fi

	UV_PROJECT_ENVIRONMENT=$(native "$home/checks/.venv-$(uname -s | cut -d_ -f1)") \
		STANDARDS_CHECKS_PROJECT=$(native "$home/checks") \
		STANDARDS_MERGED_TSCONFIG=$(native "$logs/tsconfig.json") \
		STANDARDS_COMPILER_FILES=$included STANDARDS_COMPILER_RESOLVED=$resolved \
		STANDARDS_TSGOLINT=$tsgolint OXLINT_TSGOLINT_PATH=$(native "$launcher") "$command" "$@"
}

oxlint_run() {
	oxlint_install || return 1
	run=$(mktemp -d "$install/run.XXXXXX") || return 1
	trap 'rm -rf -- "$run"' EXIT
	if ! {
		printf '{"type": "module"}\n' >"$run/package.json" &&
			cp "$standards/oxlint.config.ts" "$standards/oxlint-inspection.config.mjs" \
				"$standards/oxlint-settings.config.mjs" "$run/" &&
			mkdir "$run/oxlint-plugins" &&
			cp -r "$standards/oxlint-plugins/index.ts" "$standards/oxlint-plugins/rules" "$run/oxlint-plugins/"
	}; then
		return 1
	fi
	oxlint_config=$run/oxlint.config.ts
	if [ -z "$own" ] && [ -e oxlint.config.ts ]; then
		oxlint_config=$PWD/oxlint.config.ts
	fi
}

oxlint_audit_report() {
	local scope=$1 report=$2 config=$3 status=0
	shift 3
	oxlint_prepared "$config" --debug=files --no-error-on-unmatched-pattern "${scripts[@]}" >"$scope" ||
		return 1
	"$@" "$config" --format=json --no-error-on-unmatched-pattern "${scripts[@]}" >"$report" ||
		status=$?
	if ((status > 1)); then
		cat "$report"
		return "$status"
	fi
}

oxlint_audit() {
	local generated audit_globs path rules=$logs/oxlint-rules.json
	local -a configs paths=() scope=()
	audit_globs=$(checks typescript-audit-globs lint) || return 1
	[ -n "$audit_globs" ] || return 0
	generated=$(checks oxlint-config --audit "$@") || {
		printf '%s\n' "$generated"
		return 1
	}
	mapfile -t configs <<<"$generated"
	for path in "${scripts[@]}"; do
		paths+=("--file=$path")
	done
	scope=("$(native "$logs/oxlint-audit.json")" "$(native "$logs/oxlint-audit-files")")
	oxlint_audit_report "$logs/oxlint-audit-files" "$logs/oxlint-audit.json" \
		"${configs[0]}" oxlint_type_aware oxlint_prepared ||
		return 1
	if [ -n "${configs[1]:-}" ]; then
		oxlint_audit_report "$logs/oxlint-audit-import-files" "$logs/oxlint-audit-imports.json" \
			"${configs[1]}" oxlint_prepared || return 1
		scope+=("$(native "$logs/oxlint-audit-imports.json")" "$(native "$logs/oxlint-audit-import-files")")
	fi
	if [ "${1:-}" = --untyped ]; then
		if ! oxlint_prepared "${configs[0]}" --rules --format=json >"$rules"; then
			cat "$rules"
			return 1
		fi
		paths+=("--untyped-rules=$(native "$rules")")
	fi
	checks typescript-lint-stale "${scope[@]}" "${paths[@]}"
}

oxlint_lint() (
	local install run oxlint_config generated configs=() tsgolint untyped=() mounts=() status import_status=0 audit_status=0 ui
	((${#scripts[@]} > 0)) || return 0
	oxlint_run || return 1
	tsgolint=$(cd "$install" && node -p \
		'require.resolve(`@oxlint-tsgolint/${process.platform}-${process.arch}/tsgolint${process.platform === "win32" ? ".exe" : ""}`)') ||
		return 1

	if [ ! -f tsconfig.json ]; then
		untyped=(--untyped)
	else
		ui=$(checks typescript-layers --code --ui "${scripts[@]}") || return 1
		if [ -n "$ui" ]; then
			measured || return 1
			mounts=("--mounts=$(native "$logs/measure.jsonl")")
		fi
	fi
	mkdir -p node_modules/.cache/standards
	if ! generated=$(checks oxlint-config "${untyped[@]}" "${mounts[@]}" "--standard=$(native "$run/oxlint.config.ts")" "$(native "$oxlint_config")" "${scripts[@]}"); then
		printf '%s\n' "$generated"
		return 1
	fi

	mapfile -t configs <<<"$generated"
	oxlint_type_aware oxlint_prepared "${configs[0]}" --format=unix \
		"${scripts[@]}"
	status=$?
	if [ -n "${configs[1]:-}" ]; then
		oxlint_prepared "${configs[1]}" --format=unix --no-error-on-unmatched-pattern \
			"${scripts[@]}" || import_status=$?
	fi
	oxlint_audit "${untyped[@]}" "${mounts[@]}" "--standard=$(native "$run/oxlint.config.ts")" \
		"$(native "$oxlint_config")" "${scripts[@]}" || audit_status=$?
	((status == 0)) || return "$status"
	((import_status == 0)) || return "$import_status"
	return "$audit_status"
)

oxlint_policy() (
	local install run oxlint_config generated status=0
	local standard=$logs/oxlint.standard.json own_config=$logs/oxlint.project.json
	local inspection=$logs/oxlint.inspection.json
	if [ -n "$own" ] || [ ! -e oxlint.config.ts ]; then
		policy
		return
	fi
	oxlint_run || return 1
	if ! generated=$(checks oxlint-config "--inspection=$(native "$inspection")" "--standard=$(native "$run/oxlint.config.ts")" "$(native "$oxlint_config")"); then
		printf '%s\n' "$generated"
		return 1
	fi
	if oxlint_prepared "$generated" --print-config >"$own_config"; then
		oxlint --print-config -c "$(native "$run/oxlint.config.ts")" >"$standard" || {
			status=$?
			cat "$standard"
		}
	else
		status=$?
		cat "$own_config"
	fi
	if ((status != 0)); then
		# Oxlint may report a severity value without naming its setting.
		if [ -f "$inspection" ]; then
			checks oxlint-validate "$(native "$inspection")"
		fi
		return "$status"
	fi
	policy "--resolved=oxlint.config.ts=$(native "$own_config")" \
		"--resolved=oxlint.config.ts#inspection=$(native "$inspection")" \
		"--resolved=typescript/oxlint.config.ts=$(native "$standard")"
)

format_files() {
	local file
	while IFS= read -r -d '' file; do
		case $file in
		package-lock.json | */package-lock.json | \
			npm-shrinkwrap.json | */npm-shrinkwrap.json | \
			pnpm-lock.yaml | */pnpm-lock.yaml | \
			yarn.lock | */yarn.lock | \
			bun.lock | */bun.lock | \
			bun.lockb | */bun.lockb) ;;
		*) printf '%s\0' "$file" ;;
		esac
	done < <(project_files)
}

oxfmt_format() {
	(($# > 0)) || return 0
	local install dependencies
	local -a oxfmt_config=()
	if ! existing .oxfmtrc.json .oxfmtrc.jsonc >/dev/null; then
		oxfmt_config=(--config="$(native "$standards/.oxfmtrc.json")")
	fi
	printf -v dependencies '{"oxfmt":"%s"}' "${pins[OXFMT]}"
	tool_install oxfmt "${pins[OXFMT]}" "$dependencies" || return 1
	node "$(native "$install/node_modules/oxfmt/bin/oxfmt")" --check --no-error-on-unmatched-pattern \
		"${oxfmt_config[@]}" "$@"
}

oxfmt_selected() {
	local file index owner
	local -a files=() paths=() scopes=()
	local -A owners=() wanted=()
	mapfile -d '' -t paths <"$logs/units/format-files"
	mapfile -d '' -t scopes <"$logs/units/format-scopes"
	for index in "${!paths[@]}"; do
		owners["${paths[index]}"]=${scopes[index]}
	done
	for owner in "${selected[@]}"; do
		wanted["$owner"]=1
	done
	while IFS= read -r -d '' file; do
		owner=${owners["$file"]:-}
		if [ -z "$owner" ] || [ -n "${wanted["$owner"]:-}" ]; then
			files+=("$file")
		fi
	done < <(format_files)
	oxfmt_format "${files[@]}"
}

oxfmt_project() {
	local -a files=()
	mapfile -d '' -t files < <(format_files)
	oxfmt_format "${files[@]}"
}

measure_inputs_unchanged() {
	[ "$input_key" = "$measure_input_key" ] &&
		[ "$standards_tree" = "$measure_standards" ] &&
		cmp -s "$logs/measure-listing" "$logs/listing" &&
		return 0
	echo "measurement inputs changed since the check began; rerun the check" >&2
	return 1
}

layer_map() {
	measure_inputs_unchanged &&
		cached_output "$logs/layers.json" checks typescript-layers --code "${scripts[@]}"
}

measure_run() {
	local -a proof=()
	if [ -n "${keys["api @sources"]:-}" ] && unit_source_available &&
		checks sides "$(native "$logs/measure-listing")" typescript >"$logs/measure-sides.json" &&
		checks shell-project sides "$(native "$logs/measure-sides.json")" "$(native "$logs/measure-sides")" &&
		[ -s "$logs/measure-sides/tests" ]; then
		project_files >"$logs/measure-sides/listed"
		proof=("$(native "$logs/measure-sides/tests")")
	fi
	typescript-measure . "$(native "$logs/layers.json")" "${proof[@]}"
}

unit_source_proof() {
	[ -f "$logs/measure-sides/tests.outside-program" ] &&
		[ "$input_key" = "$measure_input_key" ] &&
		[ "$standards_tree" = "$measure_standards" ] &&
		cmp -s "$logs/listing" "$logs/measure-listing" &&
		source_workspace
}

measured() {
	layer_map || return
	cached_output "$logs/measure.jsonl" measure_run &&
		measure_inputs_unchanged
}

api() {
	measured && checks typescript-api "$(native "$logs/measure.jsonl")" && measure_inputs_unchanged
}

shell() {
	measured && checks typescript-shell "$(native "$logs/measure.jsonl")" && measure_inputs_unchanged
}

shell_share() {
	measured && checks typescript-shell-share "$(native "$logs/measure.jsonl")" && measure_inputs_unchanged
}

entry() {
	local -a manifests=()
	mapfile -d "" -t manifests < <(project_files package.json "*/package.json")
	measured && checks typescript-entry "$(native "$logs/measure.jsonl")" "${manifests[@]}" &&
		measure_inputs_unchanged
}

effect_compiler() {
	local install dependencies
	printf -v dependencies '{"@effect/tsgo":"%s","typescript":"%s"}' "${pins[EFFECT_TSGO]}" "${pins[TYPESCRIPT]}"
	tool_install effect-tsgo "${pins[EFFECT_TSGO]}-${pins[TYPESCRIPT]}" "$dependencies" >&2 || return 1
	node "$(native "$install/node_modules/@effect/tsgo/dist/effect-tsgo.cjs")" \
		"tsc@${pins[TYPESCRIPT]}" "$@"
}

effect_types() {
	effect_compiler -p "$(native "$logs/tsconfig.json")"
}

exceptions_unit oxlint_policy
workflows_unit
docs_unit doc-links
docs_unit glossary
mode_unit
format_summary="last 'Format issues found in above [0-9]+ files?|All matched files use the correct format|No files found'"
if [ -n "$keyed" ] && ((${#members[@]} > 0)); then
	batch format "$format_summary" oxfmt_selected "${members[@]}"
else
	unit format "$format_summary" oxfmt_project
fi
if [ -f tsconfig.json ]; then
	compiler_project=$(pwd -P)
	checks compiler-config \
		"$(native "$compiler_project/tsconfig.json")" \
		"$(native "$standards/tsconfig.base.json")" \
		"$(native "$compiler_project/node_modules/@types")" >"$logs/tsconfig.json" || exit 1
fi
unit lint "count '\[(Error|Warning)/|^exceptions\.toml \(' problems" \
	oxlint_lint

if [ -f tsconfig.json ]; then
	unit types "count 'error TS' errors" effect_types
fi

project_stryker_config() {
	existing stryker.{conf,config}.{json,js,mjs,cjs} .stryker.{conf,config}.{json,js,mjs,cjs}
}

knip_written() {
	local config install dependencies fallback= mode=$1
	local -a audit=()
	shift
	if [ "${1:-}" = --audit ]; then
		audit=(--audit)
		shift
	fi
	printf -v dependencies '{"knip":"%s"}' "${pins[KNIP]}"
	tool_install knip "${pins[KNIP]}" "$dependencies" || return 1
	mkdir -p node_modules/.cache/standards
	if ! project_stryker_config >/dev/null && [ -e node_modules/@stryker-mutator/core ]; then
		fallback=node_modules/.cache/standards/stryker-fallback.json
		cp "$standards/stryker.config.json" "$fallback" || return 1
	fi
	config=$(checks knip-config "$mode" ${fallback:+"$fallback"} "${audit[@]}") || return 1
	node "$(native "$install/node_modules/knip/bin/knip.js")" --no-progress \
		"$@" --config "$(native "$config")"
}

knip_audit() {
	local audit_globs production=$logs/knip-audit.json tests=$logs/knip-tests-audit.json
	audit_globs=$(checks typescript-audit-globs unused) || return 1
	[ -n "$audit_globs" ] || return 0
	rm -f "$production" "$tests" || return 1
	knip_written production --audit --production --no-exit-code --reporter json \
		--output-file "json=$(native "$production")" &&
		knip_written tests --audit --no-exit-code --reporter json \
			--output-file "json=$(native "$tests")" &&
		checks typescript-knip-stale "$(native "$production")" "$(native "$tests")"
}

knip_tests() {
	local findings status stale report=$logs/knip-tests.json
	rm -f "$report" || return 1
	findings=$(knip_written tests --reporter symbols --reporter json \
		--output-file "json=$(native "$report")" 2>&1)
	status=$?
	echo "$findings"
	if ((status > 1)) || [ ! -s "$report" ]; then
		((status != 0)) && return "$status"
		return 1
	fi
	stale=$(sed 's/\x1b\[[0-9;]*m//g' <<<"$findings" | checks knip-stale) || return 1
	[ -z "$stale" ] || {
		echo "$stale"
		status=1
	}
	knip_audit || return 1
	return "$status"
}

knip_findings="joined '^(Unused|Unlisted|Duplicate) [^(]+\([0-9]+\)|unused name \`[^\`]+\`|^exceptions\.toml .*matches no finding'"
if [ -f package.json ]; then
	unit unused "$knip_findings" knip_written production --production
	if at_least step; then
		unit unused-tests "$knip_findings" knip_tests
	fi
fi
tools_of[api]=typescript-measure
tools_of[shell]=typescript-measure
tools_of[shell-share]=typescript-measure
tools_of[entry]=typescript-measure
unit api "last 'Found [0-9]+ issues|All checks passed'" api
unit shell "last 'Found [0-9]+ issues|shell makes .*|no shell'" shell
unit shell-share "last 'Found [0-9]+ issues|shell makes .*|no shell'" shell_share
unit entry "last 'Found [0-9]+ issues|[0-9]+ runMain, [0-9]+ createRoot'" entry

standard_vitest() {
	vitest_config=
	! compgen -G 'vitest.config.*' >/dev/null && ! compgen -G 'vite.config.*' >/dev/null ||
		return 0
	vitest_config=node_modules/.cache/standards/vitest.config.ts
	mkdir -p "${vitest_config%/*}" &&
		cp "$standards/vitest.config.ts" "$standards/vitest.setup.ts" "${vitest_config%/*}/"
}

vitest_run() {
	local vitest_config
	standard_vitest || return 1
	npx --no-install vitest run ${vitest_config:+--config="$vitest_config"} "$@"
}

vitest_summary() {
	local counts slowest=
	counts=$(last 'Tests +[0-9]+ [a-z]+( \| [0-9]+ [a-z]+)*' "$1")
	if [ "$outcome" != FAIL ]; then
		slowest=$(plain "$1" | sed -nE 's/^ *✓ (.+) ([0-9]+ms)$/\2 \1/p' | slowest_ten)
	fi
	echo "${counts}${slowest:+; slowest tests: $slowest}"
}

if [ -f package.json ] && at_least step; then
	test_check=test
	mode=fast
	if full; then
		test_check=test-release
		mode=full
	fi
	if tool_free || [ -e node_modules/vitest ]; then
		unit "$test_check" vitest_summary \
			vitest_run --mode "$mode" --reporter=verbose
	else
		reported skipped "$test_check" "vitest not installed" "install it with npm install -D vitest"
	fi
fi

mutation_audit() {
	local audit_globs config report=$logs/stryker-audit.json audit_log=$logs/stryker-audit.log scope=$logs/stryker-audit.json.files.json
	audit_globs=$(checks typescript-audit-globs mutation) || return 1
	[ -n "$audit_globs" ] || return 0
	rm -f "$report" "$scope" || return 1
	cp "$standards/stryker-scope.config.mjs" node_modules/.cache/standards/ || return 1
	config=$(checks stryker-config "$(native "$stryker_config")" "$vitest_config" \
		"$(native "$logs/layers.json")" "--audit=$(native "$report")") || {
		printf '%s\n' "$config"
		return 1
	}
	if ! npx --no-install stryker run "$(native "$config")" --logLevel info --fileLogLevel off >"$audit_log" 2>&1 ||
		[ ! -s "$report" ] || [ ! -s "$scope" ]; then
		cat "$audit_log"
		return 1
	fi
	checks typescript-mutation-stale "$(native "$report")" "$(native "$scope")" "$(native "$logs/layers.json")"
}

mutation_run() {
	local vitest_config given status=0 report=$logs/stryker.log
	layer_map || return
	standard_vitest || return
	mkdir -p node_modules/.cache/standards
	if ! given=$(checks stryker-config "$(native "$stryker_config")" "$vitest_config" "$(native "$logs/layers.json")"); then
		printf '%s\n' "$given"
		return 1
	fi
	given=${given:-$stryker_given}
	npx --no-install stryker run ${given:+"$(native "$given")"} >"$report" 2>&1 || status=$?
	cat "$report"
	if ((status == 0)) || { ((status == 1)) && grep -q 'Final mutation score .* under breaking threshold ' "$report"; }; then
		mutation_audit || return 1
	fi
	return "$status"
}

if full; then

	stryker_config=$(project_stryker_config)
	stryker_given=
	if [ -z "$stryker_config" ]; then
		stryker_config=$standards/stryker.config.json
		stryker_given=$stryker_config
	fi
	if tool_free || [ -e node_modules/@stryker-mutator/core ]; then
		unit mutation "last 'mutation score (of )?[0-9.]+|Found [0-9]+ issues'" mutation_run
	else
		reported skipped mutation "@stryker-mutator/core not installed" "install it with npm install -D @stryker-mutator/core @stryker-mutator/vitest-runner"
	fi
fi
scan_units typescript,javascript,css ts,tsx,js,mjs,jsx,css

finish
