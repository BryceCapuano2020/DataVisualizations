package validate

import "encoding/json"

// This file holds the per-genre feed/review "summary preview" hooks — the teaser
// content a genre surfaces on feed/review cards. The plumbing is generic: the
// store/API call GenreSummaryPreview, which resolves the genre and dispatches to
// the genre's own summaryPreview hook (if any). All genre-specific knowledge —
// which payload fields to read, how to assemble the teaser — lives behind that
// hook, never in the store. A future genre only needs to set summaryPreview on
// its genreTable entry.

// marketResearchPreview is the small, stable teaser surfaced for a
// market-research summary card: the explainer's as-of plus a one-line headline.
type marketResearchPreview struct {
	AsOf     string `json:"as_of"`
	Headline string `json:"headline"`
}

// marketResearchSummaryPreview parses just enough of a stored market-research
// bundle to build a tiny preview teaser from payload.as_of + payload.subject.name
// + payload.sections[0].heading. It is deliberately tolerant: a malformed bundle,
// or a payload missing pieces, yields whatever can be assembled — and a wholly
// empty result (no as_of and no headline) returns nil so the field is omitted.
func marketResearchSummaryPreview(bundle []byte) *json.RawMessage {
	var probe struct {
		Payload struct {
			AsOf    string `json:"as_of"`
			Subject struct {
				Name string `json:"name"`
			} `json:"subject"`
			Sections []struct {
				Heading string `json:"heading"`
			} `json:"sections"`
		} `json:"payload"`
	}
	// A malformed bundle is the read path's concern, not ours; on a parse failure
	// we simply produce no preview.
	if err := json.Unmarshal(bundle, &probe); err != nil {
		return nil
	}
	headline := probe.Payload.Subject.Name
	if len(probe.Payload.Sections) > 0 && probe.Payload.Sections[0].Heading != "" {
		if headline != "" {
			headline += " — " + probe.Payload.Sections[0].Heading
		} else {
			headline = probe.Payload.Sections[0].Heading
		}
	}
	if probe.Payload.AsOf == "" && headline == "" {
		return nil
	}
	raw, err := json.Marshal(marketResearchPreview{AsOf: probe.Payload.AsOf, Headline: headline})
	if err != nil {
		return nil
	}
	msg := json.RawMessage(raw)
	return &msg
}

// GenreSummaryPreview returns the resolved genre's feed/review teaser for the
// stored bundle, or nil if the genre supplies none. The store/API call this
// generically — no per-genre branching outside the genre table. Resolution is
// best-effort: an empty agent_type resolves to the default genre, and an
// unknown agent_type (or a genre with no summaryPreview hook) yields nil. A
// preview is a nicety, not a validation, so this never errors.
func GenreSummaryPreview(agentType string, bundle []byte) *json.RawMessage {
	name := agentType
	if name == "" {
		name = defaultGenre
	}
	rule, ok := genreTable[name]
	if !ok || rule.summaryPreview == nil {
		return nil
	}
	return rule.summaryPreview(bundle)
}
