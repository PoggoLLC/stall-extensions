#!/usr/bin/env bash
set -euo pipefail

NAME='^[a-z0-9]+(-[a-z0-9]+)*$'
ZERO='0000000000000000000000000000000000000000'

if [[ "${EVENT}" == "workflow_dispatch" || -z "${BASE}" || "${BASE}" == "${ZERO}" ]]; then
  names=$(git ls-files --stage -- extensions | awk '$1 == "160000" { print $4 }' | cut -d/ -f2)
else
  git cat-file -e "${BASE}^{commit}"
  names=$(git diff --name-only "${BASE}" HEAD -- extensions | cut -d/ -f2)
fi

picked=()
while IFS= read -r name; do
  [[ -n "${name}" ]] || continue
  [[ "${name}" =~ ${NAME} ]] || { echo "::error::Invalid extension directory '${name}'"; exit 1; }
  git ls-files --stage -- "extensions/${name}" | awk '$1 == "160000"' | grep -q . || continue
  picked+=("${name}")
done < <(printf '%s\n' "${names}" | LC_ALL=C sort -u)

json=$(printf '%s\n' "${picked[@]+"${picked[@]}"}" | jq -Rnc '[inputs | select(length > 0)]')
echo "Extensions: ${json}"
echo "extensions=${json}" >> "${GITHUB_OUTPUT}"
