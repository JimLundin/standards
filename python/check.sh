#!/usr/bin/env bash
set -uo pipefail

standards=$(cd "$(dirname "$0")" && pwd)
source "$standards/../lib.sh"
config="$standards/pyproject.toml"
arguments "$@"
cd "$project" || exit 2
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
	python_source=$(git ls-files --cached --others --exclude-standard -z -- '*.py' '*.pyw' |
		while IFS= read -r -d '' path; do
			[ ! -f "$path" ] || printf x
		done) || exit 2
else
	python_source=$(find . \( -name .venv -o -name .git \) -prune -o \
		-type f \( -name '*.py' -o -name '*.pyw' \) -print -quit) || exit 2
fi
if [ -z "$python_source" ]; then
	echo "Skipping Python profile: no Python files in $PWD" >&2
	exit 0
fi
if [ ! -f pyproject.toml ] || [ ! -f uv.lock ]; then
	echo "Python profiles require pyproject.toml and uv.lock in $PWD; fix: declare the uv project here and run uv lock" >&2
	exit 2
fi
begin python
uv lock --check || exit 2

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
python=$(uv run --frozen -q python -V) || exit 2
units "--toolchain=$(uv --version 2>&1) $python" "${versions[@]}" \
	--project=exceptions,format,lint,types,test,test-release,immutability,purity,slop,structure,unused,unused-tests,imports,mutation,duplication,volume \
	--side=unused=sources --side=unused-tests=tests

ruff_config=(--config "$config")
if grep -qs '^\[tool\.ruff' pyproject.toml; then
	ruff_config=(--config pyproject.toml)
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
ruff_exceptions=$(checks ruff-config)
if [ -n "$ruff_exceptions" ]; then
	ruff_config+=(--config "$ruff_exceptions")
fi

mutants() {
	plain "$1" | tr '\r' '\n' | grep -oE '(🎉|🙁) [0-9]+' | tail -2 |
		sed 's/🎉/killed/; s/🙁/survived/' |
		awk '{ printf "%s%s %s", s, $2, $1; s = ", " }'
}

# mutmut keeps a mutant's result while its function is unchanged, even when
# the tests changed, so each run starts without the last one's mutants.
mutate() {
	rm -rf mutants || return
	uv run --frozen -q mutmut run || return
	local remaining
	remaining=$(uv run --frozen -q mutmut results | checks filter-mutmut) || return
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
		--json=stream --include-metadata -- "${sources[@]}" | checks slop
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
unit lint "last 'Found [0-9]+ errors?|All checks passed'" \
	uvx -q "ruff@${pins[RUFF]}" check "${ruff_config[@]}" .
environment=$(uv run --frozen -q python -c 'import sys; print(sys.executable)') || exit 2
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
	unit imports "last 'Contracts: .*|Could not find .*'" uv run --frozen -q python -c 'from importlinter.cli import lint_imports_command
lint_imports_command()'
fi
if full; then
	if ! dry && ! uv run --frozen -q python -c 'import os; os.fork' 2>/dev/null; then
		reported skipped mutation "mutmut needs os.fork" "run it on Linux, macOS or WSL"
	else
		unit mutation mutants mutate
	fi
fi
scan_units python py,pyw

finish
