package validate

import (
	"encoding/json"
	"testing"
)

// marketResearchBundleBytes builds a minimal stored-bundle fixture carrying a
// market-research payload (as_of + subject.name + sections[0].heading).
func marketResearchBundleBytes(asOf, name, heading string) []byte {
	bundle := map[string]any{
		"agent_type": genreMarketResearch,
		"payload": map[string]any{
			"as_of":   asOf,
			"subject": map[string]any{"name": name},
			"sections": []map[string]any{
				{"heading": heading},
			},
		},
	}
	raw, _ := json.Marshal(bundle)
	return raw
}

// TestGenreSummaryPreviewMarketResearch confirms the generic resolver dispatches
// to the market-research hook and assembles {as_of, headline}.
func TestGenreSummaryPreviewMarketResearch(t *testing.T) {
	b := marketResearchBundleBytes("2026-06-12T21:00:00Z", "S&P 500", "The level series over the window")
	prev := GenreSummaryPreview("market-research", b)
	if prev == nil {
		t.Fatal("expected non-nil preview for market-research, got nil")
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
	if got.Headline != "S&P 500 — The level series over the window" {
		t.Errorf("headline = %q, want 'S&P 500 — The level series over the window'", got.Headline)
	}
}

// TestGenreSummaryPreviewNilCases confirms genres with no hook (journalist /
// default) and unknown/empty agent_types yield nil without erroring or panicking.
func TestGenreSummaryPreviewNilCases(t *testing.T) {
	b := marketResearchBundleBytes("2026-06-12T21:00:00Z", "S&P 500", "Heading")
	cases := []struct {
		name      string
		agentType string
	}{
		{"journalist has no hook", "journalist"},
		{"empty resolves to default journalist", ""},
		{"unknown genre is best-effort nil", "unknown-genre"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if prev := GenreSummaryPreview(tc.agentType, b); prev != nil {
				t.Errorf("expected nil preview for %q, got %s", tc.agentType, *prev)
			}
		})
	}
}
