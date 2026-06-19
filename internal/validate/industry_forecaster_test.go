package validate

import (
	"encoding/json"
	"os"
	"strings"
	"testing"
)

// industryForecasterEnvelope loads the market-research example bundle — a known,
// fully-valid story envelope (datasets/visuals/stats all internally consistent)
// — and re-stamps it as an industry-forecaster bundle by swapping agent_type and
// replacing the payload with a complete IndustryForecasterPayload. The shared
// top-level datasets/visuals are reused untouched, so all the genre-blind
// data-integrity cross-field rules keep passing; only the genre envelope changes.
// Returns the bundle as a mutable map so individual tests can corrupt one piece.
func industryForecasterEnvelope(t *testing.T) map[string]any {
	t.Helper()
	data, err := os.ReadFile("../../schema/examples/market-research-explainer.json")
	if err != nil {
		t.Fatalf("read market-research-explainer.json: %v", err)
	}
	var m map[string]any
	if err := json.Unmarshal(data, &m); err != nil {
		t.Fatalf("unmarshal envelope: %v", err)
	}
	m["agent_type"] = genreIndustryForecaster
	m["payload"] = map[string]any{
		"as_of": "2026-06-12T21:00:00Z",
		"subject": map[string]any{
			"kind":   "technology",
			"name":   "U.S. Large-Cap Equities",
			"ticker": "SP500",
			"source": "FRED SP500",
		},
		"thesis": "The index's trailing climb is expected to extend into the next quarter as breadth broadens, per consensus analyst projections.",
		"coverage": map[string]any{
			"covered": []any{
				"Daily index level over the trailing two weeks",
				"Where the latest daily change sits within the window",
			},
			"gaps": []any{
				map[string]any{
					"what":   "Constituent-level breadth",
					"reason": "Single-name daily data was unavailable at retrieval time.",
					"as_of":  "2026-06-12T21:00:00Z",
				},
			},
		},
		"forward_claims": []any{
			map[string]any{
				"claim":  "Analyst consensus projects continued upside into the next quarter.",
				"basis":  "analyst-projection",
				"source": "Aggregated sell-side consensus, retrieved 2026-06-12.",
			},
		},
		"sections": []any{
			map[string]any{
				"kind":       "state-of-play",
				"heading":    "Where the level series stands",
				"prose":      "Over the trailing two weeks the index level rose from 5,000 to 5,400.",
				"visual_ids": []any{"v1-sp500_daily_close"},
			},
			map[string]any{
				"kind":    "trajectory",
				"heading": "The forward read",
				"prose":   "Per cited analyst consensus, the climb is expected to extend into the next quarter.",
			},
			map[string]any{
				"kind":    "limits",
				"heading": "What this forecast does not establish",
				"prose":   "Projections are attributed, not proven; nothing here is causal and nothing is advice.",
			},
		},
		"watch_items": []any{
			"Whether constituent breadth data becomes available",
		},
		"limits": "Descriptive plus attributed forward read only. No causal claim, no advice; the projection is a sourced attribution, not a recomputed surface.",
	}
	return m
}

// TestIndustryForecasterBundleValidates: a complete industry-forecaster bundle —
// agent_type:"industry-forecaster" plus a full payload (non-empty forward_claims
// and sections, a thesis) over a valid shared envelope — passes Bundle().
func TestIndustryForecasterBundleValidates(t *testing.T) {
	m := industryForecasterEnvelope(t)
	raw, err := json.Marshal(m)
	if err != nil {
		t.Fatalf("marshal bundle: %v", err)
	}
	story, err := Bundle(raw)
	if err != nil {
		t.Fatalf("expected a valid industry-forecaster bundle to pass, got: %v", err)
	}
	if story.AgentType != genreIndustryForecaster {
		t.Errorf("expected agent_type %q to round-trip, got %q", genreIndustryForecaster, story.AgentType)
	}
	if len(story.Payload) == 0 {
		t.Error("expected the industry-forecaster payload to round-trip onto the Story struct")
	}
}

// TestIndustryForecasterGroundsOnlyClaimValidates: a forward_claims entry with NO
// source but a grounds list referencing a real top-level visual id satisfies the
// schema anyOf (source OR grounds) — the data-grounded path for the agent's own
// (unsourced) forecast. The reused envelope ships visual id "v1-sp500_daily_close".
func TestIndustryForecasterGroundsOnlyClaimValidates(t *testing.T) {
	m := industryForecasterEnvelope(t)
	payload := m["payload"].(map[string]any)
	payload["forward_claims"] = []any{
		map[string]any{
			"claim":   "The trailing climb is projected to extend into the next quarter.",
			"basis":   "trend-extrapolation",
			"grounds": []any{"v1-sp500_daily_close"},
		},
	}
	raw, err := json.Marshal(m)
	if err != nil {
		t.Fatalf("marshal bundle: %v", err)
	}
	if _, err := Bundle(raw); err != nil {
		t.Fatalf("expected a grounds-justified (no source) forward claim to validate, got: %v", err)
	}
}

// TestIndustryForecasterUnjustifiedClaimRejected: a forward_claims entry with NEITHER
// a source NOR grounds violates the schema anyOf and is rejected — the schema itself
// enforces "at least one justification path".
func TestIndustryForecasterUnjustifiedClaimRejected(t *testing.T) {
	m := industryForecasterEnvelope(t)
	payload := m["payload"].(map[string]any)
	payload["forward_claims"] = []any{
		map[string]any{
			"claim": "The trailing climb is projected to extend into the next quarter.",
			"basis": "trend-extrapolation",
		},
	}
	raw, err := json.Marshal(m)
	if err != nil {
		t.Fatalf("marshal bundle: %v", err)
	}
	if _, err := Bundle(raw); err == nil {
		t.Fatal("expected a forward claim with neither source nor grounds to be rejected, got nil")
	}
}

// TestIndustryForecasterMissingPayloadFails: agent_type:"industry-forecaster" with
// NO payload is rejected — the JSON Schema's allOf then-branch (and the genre
// table's payloadRequired mirror) require a payload for this genre.
func TestIndustryForecasterMissingPayloadFails(t *testing.T) {
	m := industryForecasterEnvelope(t)
	delete(m, "payload")
	raw, err := json.Marshal(m)
	if err != nil {
		t.Fatalf("marshal bundle: %v", err)
	}
	if _, err := Bundle(raw); err == nil {
		t.Fatal("expected an industry-forecaster bundle without a payload to be rejected, got nil")
	}
}

// TestIndustryForecasterIncompletePayloadFails: a payload missing a required field
// (forward_claims) is rejected against #/$defs/IndustryForecasterPayload.
func TestIndustryForecasterIncompletePayloadFails(t *testing.T) {
	m := industryForecasterEnvelope(t)
	delete(m["payload"].(map[string]any), "forward_claims")
	raw, err := json.Marshal(m)
	if err != nil {
		t.Fatalf("marshal bundle: %v", err)
	}
	if _, err := Bundle(raw); err == nil {
		t.Fatal("expected a payload missing forward_claims to be rejected, got nil")
	}
}

// TestIndustryForecasterSummaryPreview: GenreSummaryPreview for a valid bundle
// returns non-nil and folds the thesis into the headline teaser; a malformed
// bundle yields nil.
func TestIndustryForecasterSummaryPreview(t *testing.T) {
	m := industryForecasterEnvelope(t)
	raw, err := json.Marshal(m)
	if err != nil {
		t.Fatalf("marshal bundle: %v", err)
	}
	prev := GenreSummaryPreview(genreIndustryForecaster, raw)
	if prev == nil {
		t.Fatal("expected non-nil preview for industry-forecaster, got nil")
	}
	var got struct {
		AsOf     string `json:"as_of"`
		Headline string `json:"headline"`
	}
	if err := json.Unmarshal(*prev, &got); err != nil {
		t.Fatalf("unmarshal preview: %v", err)
	}
	if got.AsOf != "2026-06-12T21:00:00Z" {
		t.Errorf("as_of = %q, want 2026-06-12T21:00:00Z", got.AsOf)
	}
	if !strings.HasPrefix(got.Headline, "U.S. Large-Cap Equities — ") {
		t.Errorf("headline = %q, want it to start with the subject name + thesis", got.Headline)
	}
	if !strings.Contains(got.Headline, "expected to extend") {
		t.Errorf("headline = %q, want it to include the thesis teaser", got.Headline)
	}

	// A malformed (non-JSON) bundle yields nil, never panics.
	if mal := GenreSummaryPreview(genreIndustryForecaster, []byte("{not json")); mal != nil {
		t.Errorf("expected nil preview for malformed bundle, got %s", *mal)
	}
}

// TestIndustryForecasterSummaryPreviewTruncatesThesis: a thesis longer than the
// teaser cap is clipped and ellipsized so a long throughline never blows out a card.
func TestIndustryForecasterSummaryPreviewTruncatesThesis(t *testing.T) {
	long := strings.Repeat("a", industryForecasterThesisMax+50)
	bundle := map[string]any{
		"agent_type": genreIndustryForecaster,
		"payload": map[string]any{
			"as_of":   "2026-06-12T21:00:00Z",
			"subject": map[string]any{"name": "X"},
			"thesis":  long,
		},
	}
	raw, _ := json.Marshal(bundle)
	prev := GenreSummaryPreview(genreIndustryForecaster, raw)
	if prev == nil {
		t.Fatal("expected non-nil preview, got nil")
	}
	var got struct {
		Headline string `json:"headline"`
	}
	if err := json.Unmarshal(*prev, &got); err != nil {
		t.Fatalf("unmarshal preview: %v", err)
	}
	// "X — " + 120 runes + "…"
	if !strings.HasSuffix(got.Headline, "…") {
		t.Errorf("expected an ellipsized headline, got %q", got.Headline)
	}
	if cnt := strings.Count(got.Headline, "a"); cnt != industryForecasterThesisMax {
		t.Errorf("expected the thesis clipped to %d runes, got %d", industryForecasterThesisMax, cnt)
	}
}

// TestIndustryForecasterExampleValidates: the committed reference example bundle
// (schema/examples/industry-forecaster-story.json) — built with BundleBuilder so
// every stat recompute-passes by construction — is server-authoritatively valid.
// This mirrors TestBaselineExamplesStillValidate for the new genre: the on-disk
// example must pass Bundle() (full JSON Schema + cross-field rules) unchanged.
func TestIndustryForecasterExampleValidates(t *testing.T) {
	data, err := os.ReadFile("../../schema/examples/industry-forecaster-story.json")
	if err != nil {
		t.Fatalf("read industry-forecaster-story.json: %v", err)
	}
	story, err := Bundle(data)
	if err != nil {
		t.Fatalf("expected the industry-forecaster example to validate, got: %v", err)
	}
	if story.AgentType != genreIndustryForecaster {
		t.Errorf("expected agent_type %q, got %q", genreIndustryForecaster, story.AgentType)
	}
	if len(story.Payload) == 0 {
		t.Error("expected the example's payload to round-trip onto the Story struct")
	}
}

// TestIndustryForecasterUnknownAgentTypeStillRejected: the agent_type enum stays
// closed — a bogus genre is rejected even alongside the new one.
func TestIndustryForecasterUnknownAgentTypeStillRejected(t *testing.T) {
	m := industryForecasterEnvelope(t)
	m["agent_type"] = "industry-soothsayer"
	raw, _ := json.Marshal(m)
	if _, err := Bundle(raw); err == nil {
		t.Fatal("expected an unknown agent_type to be rejected by the closed enum, got nil")
	}
}
