#!/usr/bin/env bash
# seed.sh — smoke-test the DataViz API by POSTing + publishing the seeded stories.
#
# Usage:
#   AUTH_TOKEN=secret ./scripts/seed.sh
#
# Assumes the server is running on localhost:8080. Override with BASE_URL.
#
# Seeds TWO published stories so the feed has more than one piece:
#   1. the broadband flagship (the demo's certified correlation story), and
#   2. the annotated child-mortality story (a second, distinct piece).

set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8080}"
TOKEN="${AUTH_TOKEN:?AUTH_TOKEN must be set}"
EXAMPLES="${BASH_SOURCE%/*}/../schema/examples"
# The broadband flagship carries the stats-linked correlation visual the demo's Act 2 + the
# flagship /story page operate on, so `make seed` brings up the verifiable story out of the box.
FLAGSHIP="${EXAMPLES}/broadband-unemployment.json"
# A second, distinct story so the feed isn't a single piece.
SECOND="${EXAMPLES}/example-story-annotated.json"

echo "=== Health check ==="
curl -sf "${BASE_URL}/api/healthz" | jq .

# publish_story BUNDLE — POST a bundle as a draft, then publish it. Echoes the slug/title/status.
publish_story() {
  local bundle="$1"
  echo ""
  echo "=== POST /api/stories (submit ${bundle##*/} as draft) ==="
  local response story_id
  response=$(curl -sf -X POST "${BASE_URL}/api/stories" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    --data-binary @"${bundle}")
  echo "${response}" | jq .
  story_id=$(echo "${response}" | jq -r '.id')
  echo "Story ID: ${story_id}"

  echo ""
  echo "=== POST /api/stories/${story_id}/publish ==="
  curl -sf -X POST "${BASE_URL}/api/stories/${story_id}/publish" \
    -H "Authorization: Bearer ${TOKEN}" | jq '.slug, .title, .status'
}

publish_story "${FLAGSHIP}"
publish_story "${SECOND}"

echo ""
echo "=== GET /api/admin/drafts ==="
curl -sf "${BASE_URL}/api/admin/drafts" \
  -H "Authorization: Bearer ${TOKEN}" | jq .

echo ""
echo "=== GET /api/stories (list published) ==="
curl -sf "${BASE_URL}/api/stories" | jq .

echo ""
echo "=== GET /api/stories/broadband-unemployment-by-county (full bundle) ==="
curl -sf "${BASE_URL}/api/stories/broadband-unemployment-by-county" | jq '.slug, .title, .status'

echo ""
echo "All smoke tests passed."
