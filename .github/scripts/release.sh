#!/usr/bin/env bash
set -euo pipefail
umask 077

DIR="$1"
ID='^[a-z0-9]+(-[a-z0-9]+)*$'
VERSION='^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$'
HOST='^[0-9]{4}-(0[1-9]|1[0-2])$'
FILES='icon.png index.js manifest.json release.json'

fail() { echo "::error::$1"; exit 1; }

[[ "${EXTENSION}" =~ ${ID} ]] || fail "Invalid extension '${EXTENSION}'"
[[ "${R2_PUBLIC_URL}" =~ ^https://[A-Za-z0-9.-]+(/[A-Za-z0-9._-]+)*$ ]] || fail "R2_PUBLIC_URL must be an https url"
[[ "${SYNC_ENDPOINT}" =~ ^https:// ]] || fail "SYNC_ENDPOINT must be an https url"
[[ "${CLOUDFLARE_ACCOUNT_ID}" =~ ^[a-f0-9]{32}$ ]] || fail "CLOUDFLARE_ACCOUNT_ID looks wrong"
[[ "${R2_BUCKET_NAME}" =~ ^[a-z0-9][a-z0-9-]{1,62}$ ]] || fail "R2_BUCKET_NAME looks wrong"

[[ "$(cd "${DIR}" && ls -A | LC_ALL=C sort | xargs)" == "${FILES}" ]] \
  || fail "The release must contain exactly: ${FILES}"
for file in ${FILES}; do
  [[ -f "${DIR}/${file}" && ! -L "${DIR}/${file}" ]] || fail "${file} isn't a regular file"
done

id=$(jq -er '.id | strings' "${DIR}/release.json")
version=$(jq -er '.version | strings' "${DIR}/release.json")
host=$(jq -er '.host | strings' "${DIR}/release.json")
[[ "${id}" =~ ${ID} ]] || fail "Invalid id"
[[ "${version}" =~ ${VERSION} ]] || fail "Invalid version"
[[ "${host}" =~ ${HOST} ]] || fail "Invalid host"
[[ "${id}" == "${EXTENSION}" ]] || fail "extensions/${EXTENSION} can only publish the id '${EXTENSION}', not '${id}'"
jq -e --arg id "${id}" --arg version "${version}" --arg host "${host}" \
  '.id == $id and .version == $version and .host == $host' "${DIR}/manifest.json" >/dev/null \
  || fail "manifest.json and release.json disagree"

for file in index.js icon.png; do
  expected=$(jq -er --arg file "${file}" '.sha256[$file] | strings' "${DIR}/release.json")
  actual=$(sha256sum "${DIR}/${file}" | cut -d' ' -f1)
  [[ "${expected}" == "${actual}" ]] || fail "${file} doesn't match its sha256"
done

endpoint="https://${CLOUDFLARE_ACCOUNT_ID}.r2.cloudflarestorage.com"
export AWS_DEFAULT_REGION=auto AWS_EC2_METADATA_DISABLED=true AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null

upload() {
  local file="$1" key="${id}/${version}/$1" type="$2" md5 etag err
  md5=$(md5sum "${DIR}/${file}" | cut -d' ' -f1)
  err=$(mktemp)
  if etag=$(aws s3api head-object --endpoint-url "${endpoint}" --bucket "${R2_BUCKET_NAME}" --key "${key}" \
      --query ETag --output text 2>"${err}"); then
    [[ "${etag//\"/}" == "${md5}" ]] || fail "${key} already exists with different content; bump the version"
    echo "${key} is already uploaded"
    return
  fi
  grep -qE '(404|Not Found)' "${err}" || { cat "${err}"; fail "Couldn't check ${key}"; }
  aws s3api put-object --endpoint-url "${endpoint}" --bucket "${R2_BUCKET_NAME}" --key "${key}" \
    --body "${DIR}/${file}" --content-type "${type}" --content-md5 "$(openssl dgst -md5 -binary "${DIR}/${file}" | base64)" \
    --cache-control "public, max-age=31536000, immutable" >/dev/null
  echo "Uploaded ${key}"
}

upload index.js "text/javascript; charset=utf-8"
upload icon.png "image/png"

payload=$(mktemp)
headers=$(mktemp)
trap 'rm -f "${payload}" "${headers}"' EXIT
jq --arg icon "${R2_PUBLIC_URL}/${id}/${version}/icon.png" '.icon = $icon' "${DIR}/manifest.json" > "${payload}"
printf 'Authorization: Bearer %s\n' "${EXTENSIONS_GITHUB_KEY}" > "${headers}"

status=$(curl --silent --show-error --output /dev/stderr --write-out '%{http_code}' \
  --proto '=https' --tlsv1.2 --max-time 60 --max-redirs 0 \
  -X POST "${SYNC_ENDPOINT}" \
  -H @"${headers}" -H "Content-Type: application/json" \
  --data-binary @"${payload}")
[[ "${status}" == 200 || "${status}" == 201 ]] || fail "Sync failed with HTTP ${status}"
echo "Published ${id}@${version} (host ${host})"
