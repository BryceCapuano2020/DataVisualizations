package validate

import (
	"encoding/json"
	"fmt"
)

// This file holds the genre-aware enforcement layer. It runs AFTER JSON-Schema
// validation and AFTER the existing cross-field passes in Bundle(). For the only
// genre that exists today — journalist — it is intentionally a no-op: the
// journalist's required top-level fields are already enforced by the JSON
// Schema's top-level `required` array, so re-checking them here can never reject
// a bundle that the schema already accepted. The layer exists so future genres
// can declare their own required/forbidden top-level fields and (eventually)
// payload requirements in one in-package table, without touching Bundle().

// genreJournalist is the agent_type value for the journalist genre. An absent
// agent_type resolves to this (the default genre).
const genreJournalist = "journalist"

// genreMarketResearch is the agent_type value for the market-research genre — the
// first payload-bearing genre. Unlike journalist it REQUIRES a non-empty
// top-level `payload` (validated against #/$defs/MarketResearchPayload by the JSON
// Schema); the genre table's payloadRequired flag is the structural belt-and-
// suspenders mirror of that schema requirement.
const genreMarketResearch = "market-research"

// genreIndustryForecaster is the agent_type value for the industry-forecaster
// genre — a forward-looking, payload-bearing genre. Like market-research it
// REQUIRES a non-empty top-level `payload` (validated against
// #/$defs/IndustryForecasterPayload by the JSON Schema's allOf branch); the genre
// table's payloadRequired flag is the structural mirror of that schema
// requirement.
const genreIndustryForecaster = "industry-forecaster"

// defaultGenre is the genre assumed when a bundle carries no agent_type.
const defaultGenre = genreJournalist

// baseRequiredTopLevel mirrors the JSON Schema's top-level `required` array
// (story.schema.json) — the genre-NEUTRAL story envelope every genre shares.
// The JSON Schema is the canonical source of truth and already enforces these;
// this slice is a documented, test-pinned mirror so the genre table is
// self-describing. It must stay equal to the schema's top-level `required` —
// TestJournalistRequiredMirrorsSchema pins that, so the two cannot drift. Do NOT
// add requirements here that the schema does not also require: that would reject
// bundles the schema accepts and break byte-identical journalist behavior. The
// journalist rule references this slice directly; a future genre would share the
// SAME slice (single source of truth for the shared envelope) rather than
// duplicating the literal.
var baseRequiredTopLevel = []string{
	"slug", "title", "dek", "topic_tags",
	"status", "published_at", "datasets", "visuals",
}

// journalistRequiredTopLevel is the journalist genre's required envelope: the
// shared base envelope (journalist adds no extra required fields). Kept as a
// named alias so existing references (and TestJournalistRequiredMirrorsSchema)
// read clearly; it is the same backing slice as baseRequiredTopLevel.
var journalistRequiredTopLevel = baseRequiredTopLevel

// genreRule describes the top-level contract for one agent genre.
type genreRule struct {
	// name is the agent_type value this rule applies to.
	name string
	// requiredTopLevel lists top-level fields that MUST be present for this genre.
	requiredTopLevel []string
	// forbiddenTopLevel lists top-level fields that MUST be absent for this genre.
	// May be empty (journalist forbids nothing).
	forbiddenTopLevel []string
	// payloadRequired, when true, requires a non-empty top-level `payload`.
	// Journalist: false (payload is optional). Reserved for future genres.
	payloadRequired bool
	// summaryPreview, when non-nil, extracts a small genre-specific teaser (e.g.
	// an as-of + one-line headline) from the stored bundle for feed/review cards.
	// nil (journalist/default) => no preview, card unchanged. Any future genre
	// supplies its own.
	summaryPreview func(bundle []byte) *json.RawMessage
}

// genreTable is the in-package registry of genre contracts, keyed by agent_type.
// Today it holds exactly one entry — journalist — whose contract mirrors the
// schema and forbids nothing, making enforcement a no-op for journalist bundles.
// Future genres are added here, not by editing Bundle().
var genreTable = map[string]genreRule{
	genreJournalist: {
		name:              genreJournalist,
		requiredTopLevel:  journalistRequiredTopLevel,
		forbiddenTopLevel: nil,
		payloadRequired:   false,
		// Journalist supplies no feed/review preview (summaryPreview left nil),
		// so journalist cards are byte-unchanged.
	},
	// market-research shares the genre-neutral base envelope (reusing
	// baseRequiredTopLevel — the single source of truth for the shared shape,
	// NOT a duplicated literal) and forbids nothing, but REQUIRES a non-empty
	// top-level payload. That payloadRequired flag is the structural mirror of
	// the JSON Schema's market-research allOf branch, which validates the payload
	// against #/$defs/MarketResearchPayload.
	genreMarketResearch: {
		name:              genreMarketResearch,
		requiredTopLevel:  baseRequiredTopLevel,
		forbiddenTopLevel: nil,
		payloadRequired:   true,
		summaryPreview:    marketResearchSummaryPreview,
	},
	// industry-forecaster, like market-research, shares the genre-neutral base
	// envelope and forbids nothing but REQUIRES a non-empty top-level payload.
	// That payloadRequired flag is the structural mirror of the JSON Schema's
	// industry-forecaster allOf branch, which validates the payload against
	// #/$defs/IndustryForecasterPayload.
	genreIndustryForecaster: {
		name:              genreIndustryForecaster,
		requiredTopLevel:  baseRequiredTopLevel,
		forbiddenTopLevel: nil,
		payloadRequired:   true,
		summaryPreview:    industryForecasterSummaryPreview,
	},
}

// resolveGenre returns the genre rule for a parsed Story: its agent_type if
// present, else the default (journalist). An agent_type that is non-empty but
// not in genreTable is an error. NOTE: the JSON-Schema agent_type enum already
// rejects unknown genres before Bundle() reaches this code, so this branch is
// defense-in-depth — it only fires if a Story is constructed directly,
// bypassing schema validation.
func resolveGenre(story *Story) (genreRule, error) {
	name := story.AgentType
	if name == "" {
		name = defaultGenre
	}
	rule, ok := genreTable[name]
	if !ok {
		return genreRule{}, fmt.Errorf("unknown agent_type %q (no genre rule registered)", name)
	}
	return rule, nil
}

// enforceGenre applies the resolved genre's top-level contract to a bundle. It
// receives the raw bundle decoded as a generic map (top-level keys only matter
// here) so it can check presence/absence of top-level fields independent of the
// Story struct's fixed shape. It returns a slice of human-readable errors in the
// same style as the other cross-field passes; an empty slice means OK.
//
// For journalist this is a no-op: every required field is already guaranteed
// present by the schema, and nothing is forbidden — so a bundle the schema
// accepted can never fail here.
func enforceGenre(rule genreRule, top map[string]json.RawMessage) []string {
	var errs []string
	for _, field := range rule.requiredTopLevel {
		if _, present := top[field]; !present {
			errs = append(errs, fmt.Sprintf(
				"genre %q requires top-level field %q which is missing", rule.name, field,
			))
		}
	}
	for _, field := range rule.forbiddenTopLevel {
		if _, present := top[field]; present {
			errs = append(errs, fmt.Sprintf(
				"genre %q forbids top-level field %q which is present", rule.name, field,
			))
		}
	}
	if rule.payloadRequired {
		if pl, present := top["payload"]; !present || len(pl) == 0 || string(pl) == "null" {
			errs = append(errs, fmt.Sprintf(
				"genre %q requires a non-empty top-level payload", rule.name,
			))
		}
	}
	return errs
}
