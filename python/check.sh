#!/usr/bin/env bash
set -uo pipefail

standards=$(cd "$(dirname "$0")" && pwd)
source "$standards/../lib.sh"
config="$standards/pyproject.toml"
arguments "$@"
cd "$project" || exit 2
begin python

# A check's key holds the pinned version of the tool it runs.
versions=(
	"--tool=format=${pins[RUFF]}"
	"--tool=lint=${pins[RUFF]}"
	"--tool=types=${pins[BASEDPYRIGHT]}"
	"--tool=unused=${pins[VULTURE]}"
	"--tool=unused-tests=${pins[VULTURE]}"
	"--tool=imports=${pins[IMPORT_LINTER]}"
	"--tool=slop=${pins[AST_GREP]}"
)
scan_versions
# The Python uv resolves for the project, at the pin, as every check runs it.
python=$(uv run --no-project -q python -V 2>&1)
if [ -f uv.lock ]; then
	python=$(uv run --frozen -q python -V 2>&1)
fi
units "--toolchain=$(uv --version 2>&1) $python" "${versions[@]}" \
	--project=exceptions,format,lint,types,test,test-release,immutability,purity,slop,structure,unused,unused-tests,imports,duplication,volume \
	--module=mutation --side=unused=sources --side=unused-tests=tests

ruff_config=(--config "$config")
if grep -qs '^\[tool\.ruff' pyproject.toml; then
	ruff_config=()
fi
sources=()
source_files=()
test_files=()
if checks sides "$(native "$logs/listing")" python >"$logs/sides.json" &&
	checks shell-project sides "$(native "$logs/sides.json")" "$(native "$logs/sides")"; then
	mapfile -d '' -t sources <"$logs/sides/files"
	mapfile -d '' -t source_files <"$logs/sides/sources"
	mapfile -d '' -t test_files <"$logs/sides/tests"
else
	failing sides "the sides check failed"
	finish
	exit "$?"
fi
ruff_base=("${ruff_config[@]}")
ruff_exceptions=$(checks ruff-config)
if [ -n "$ruff_exceptions" ]; then
	ruff_config+=(--config "$ruff_exceptions")
fi

lint_findings() {
	local lint_status=0 probe_status=0 defaults
	local -a ruff=(uvx -q "ruff@${pins[RUFF]}" check)
	"${ruff[@]}" "${ruff_config[@]}" . || lint_status=$?
	((lint_status < 2)) || return "$lint_status"
	[ -f exceptions.toml ] || return "$lint_status"
	defaults=$(checks ruff-config --without-exceptions) || return
	if [ "$defaults" != "$ruff_exceptions" ]; then
		"${ruff[@]}" "${ruff_base[@]}" --config "$defaults" --show-files . \
			>"$logs/ruff-files" || return
		"${ruff[@]}" "${ruff_base[@]}" --config "$defaults" --output-format=json . \
			>"$logs/ruff-findings.json" || probe_status=$?
		((probe_status < 2)) || return "$probe_status"
		checks ruff-stale "$(native "$logs/ruff-files")" "${sources[@]}" \
			<"$logs/ruff-findings.json" || return
	fi
	return "$lint_status"
}

mutants() {
	local found
	found=$(plain "$1" | tr '\r' '\n' | grep -oE '(🎉|🙁) [0-9]+' | tail -2 |
		sed 's/🎉/killed/; s/🙁/survived/' |
		awk '{ printf "%s%s %s", s, $2, $1; s = ", " }')
	echo "${found:-$(ending "$1")}"
}

# The start of the names mutmut gives a module's mutants: it drops a leading
# src and a package's __init__.
mutants_of() {
	local module=${1%.py*}
	module=${module#src/}
	module=${module%/__init__}
	echo "${module//\//.}.x"
}

# Mutation is a unit a module, so a run mutates the modules in `selected`,
# those without a recorded pass. mutmut keeps a mutant's result while its
# function is unchanged, even when the tests changed, so each run starts
# without the last one's mutants; the keys decide what a run reuses.
mutate() {
	rm -rf mutants
	local remaining module name status=0
	local -a named=()
	: >"$logs/mutmut-modules"
	for module in "${selected[@]}"; do
		name=$(mutants_of "$module")
		named+=("${name}_*" "${name}ǁ*")
		printf '%s\n' "${name}_" "${name}ǁ" >>"$logs/mutmut-modules"
	done
	uv run --frozen -q mutmut run "${named[@]}" 2>&1 | tee "$logs/mutmut-run" || status=$?
	if ((status != 0)); then
		grep -q 'Filtered for specific mutants, but nothing matches' "$logs/mutmut-run" || return "$status"
		echo "no mutants in ${#selected[@]} modules"
		return 0
	fi
	uv run --frozen -q mutmut results >"$logs/mutmut-results-all" || return
	awk 'NR == FNR { starts[$0]; next }
	     { for (start in starts) if (index($1, start) == 1) { print; next } }' \
		"$logs/mutmut-modules" "$logs/mutmut-results-all" >"$logs/mutmut-results"
	remaining=$(checks filter-mutmut "--run-log=$(native "$logs/mutmut-run")" "${selected[@]}" \
		<"$logs/mutmut-results") || return
	echo "$remaining"
	[ -z "$remaining" ]
}

# The release's tests and their coverage are one unit, so the report reads
# only the data of the run before it.
measured() {
	uv run --frozen -q python -m coverage run -m pytest -q "${thorough[@]}" &&
		uv run --frozen -q python -m coverage report
}

slop_findings() {
	if ((${#sources[@]} == 0)); then
		checks slop </dev/null
		return
	fi
	uvx -q --from "ast-grep-cli==${pins[AST_GREP]}" ast-grep scan \
		--config "$(native "$standards/slop/sgconfig.yml")" \
		--json=stream --include-metadata -- "${sources[@]}" \
		>"$logs/ast-grep-findings.jsonl" || return
	checks slop "${sources[@]}" <"$logs/ast-grep-findings.jsonl"
}

covered() {
	echo "$(summed 'passed|failed|errors?' "$1"); coverage $(last '[0-9]+%' "$1")"
}

exceptions_unit
workflows_unit
docs_unit doc-links
docs_unit glossary
mode_unit
unit format "last '[0-9]+ files? (would be reformatted|already formatted).*'" \
	uvx -q "ruff@${pins[RUFF]}" format "${ruff_config[@]}" --check .
tools_of[lint]=uvx
unit lint "last '[0-9]+ errors?|All checks passed|Found [0-9]+ issues'" lint_findings
if [ -f uv.lock ]; then
	environment=$(uv run --frozen -q python -c 'import sys; print(sys.executable)')
	types_config=pyproject.toml
	if ! grep -qs '^\[tool\.basedpyright\]' pyproject.toml; then
		# extraPaths makes the project's own package resolve as local code.
		types_config=$(native "$logs")
		checks basedpyright-config \
			"$(native "$config")" "$(native "$PWD/src")" "$(native "$PWD")" \
			>"$logs/pyrightconfig.json" || exit 2
	fi
	unit types "last '[0-9]+ errors?, [0-9]+ warnings?'" \
		uvx -q "basedpyright@${pins[BASEDPYRIGHT]}" --project "$types_config" \
		--pythonpath "$environment" "${sources[@]}"
	if full; then
		thorough=(-m "")
		if grep -rqsE --include=conftest.py 'register_profile\(\s*"full"' .; then
			thorough+=(--hypothesis-profile=full)
		fi
		tools_of[test-release]=uv
		unit test-release covered measured
	elif at_least step; then
		unit test "summed 'passed|failed|errors?'" \
			uv run --frozen -q python -m pytest -q
	fi
else
	reported line types skip "no uv.lock"
	if at_least step; then
		reported line test skip "no uv.lock"
	fi
fi
unit immutability "last 'Found [0-9]+ issues|All checks passed'" \
	checks immutability "${sources[@]}"
unit purity "last 'Found [0-9]+ issues|All checks passed'" \
	checks purity "${sources[@]}"
tools_of[slop]=uvx
unit slop "last 'Found [0-9]+ issues|All checks passed'" slop_findings
unit structure "last 'Found [0-9]+ issues|All checks passed'" \
	checks structure "${sources[@]}"
if ((${#source_files[@]} > 0)); then
	unit unused "count ': unused ' findings" \
		checks vulture --side=sources "${sources[@]}"
fi
if ((${#test_files[@]} > 0)); then
	unit unused-tests "count ': unused ' findings" \
		checks vulture --side=tests "${sources[@]}"
fi
if grep -qs "tool.importlinter" pyproject.toml || [ -f .importlinter ]; then
	imports=(uvx -q --from "import-linter==${pins[IMPORT_LINTER]}" lint-imports)
	if [ -f uv.lock ]; then
		# Windows application control can block venv entry-point launchers.
		imports=(uv run --frozen -q python -c
			'from importlinter.cli import lint_imports_command
lint_imports_command()')
	fi
	unit imports "last 'Contracts: .*|Could not find .*'" "${imports[@]}"
fi
if full; then
	if [ ! -f uv.lock ]; then
		reported line mutation skip "no uv.lock"
	elif ! dry && ! uv run --frozen -q python -c 'import os; os.fork' 2>/dev/null; then
		reported skipped mutation "mutmut needs os.fork" "run it on Linux, macOS or WSL"
	elif ((${#source_files[@]} > 0)); then
		noun=modules
		batch mutation mutants mutate "${source_files[@]}"
	fi
fi
scan_units python py,pyw

finish
