#!/usr/bin/env bash
# seed.sh — smoke-test the DataViz API by POSTing the example story.
#
# Usage:
#   AUTH_TOKEN=secret ./scripts/seed.sh
#
# Assumes the server is running on localhost:8080. Override with BASE_URL.

set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8080}"
TOKEN="${AUTH_TOKEN:?AUTH_TOKEN must be set}"
# The annotated flagship carries the stats-linked correlation visual, so `make seed`
# brings up a story that exercises the interactive verification mode out of the box.
EXAMPLE="${BASH_SOURCE%/*}/../schema/examples/example-story-annotated.json"

echo "=== Health check ==="
curl -sf "${BASE_URL}/api/healthz" | jq .

echo ""
echo "=== POST /api/stories (submit example story as draft) ==="
RESPONSE=$(curl -sf -X POST "${BASE_URL}/api/stories" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  --data-binary @"${EXAMPLE}")
echo "${RESPONSE}" | jq .

STORY_ID=$(echo "${RESPONSE}" | jq -r '.id')
echo ""
echo "Story ID: ${STORY_ID}"

echo ""
echo "=== GET /api/admin/drafts ==="
curl -sf "${BASE_URL}/api/admin/drafts" \
  -H "Authorization: Bearer ${TOKEN}" | jq .

echo ""
echo "=== POST /api/stories/${STORY_ID}/publish ==="
curl -sf -X POST "${BASE_URL}/api/stories/${STORY_ID}/publish" \
  -H "Authorization: Bearer ${TOKEN}" | jq .

echo ""
echo "=== GET /api/stories (list published) ==="
curl -sf "${BASE_URL}/api/stories" | jq .

echo ""
echo "=== GET /api/stories/global-child-mortality-decline-annotated (full bundle) ==="
curl -sf "${BASE_URL}/api/stories/global-child-mortality-decline-annotated" | jq '.slug, .title, .status'

echo ""
echo "All smoke tests passed."
