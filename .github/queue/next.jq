($heads | split("\n") | map(select(length > 0) | split("\t")[1] | ltrimstr("refs/heads/"))) as $waiting
| ($runs[0].workflow_runs
    | group_by(.head_branch)
    | map({key: .[0].head_branch, value: (map(.created_at) | max)})
    | from_entries) as $pushed
| ($waiting | sort_by($pushed[.] // "") | first // "") as $branch
| "branch=\($branch)", "name=\($branch | ltrimstr("queue/"))"
