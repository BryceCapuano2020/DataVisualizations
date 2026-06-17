package validate

import (
	"encoding/json"
	"os"
	"reflect"
	"testing"
)

// TestResolveGenreDefaultsToJournalist: a Story with no agent_type resolves to
// the journalist genre rule.
func TestResolveGenreDefaultsToJournalist(t *testing.T) {
	rule, err := resolveGenre(&Story{})
	if err != nil {
		t.Fatalf("expected absent agent_type to resolve, got: %v", err)
	}
	if rule.name != genreJournalist {
		t.Errorf("expected default genre %q, got %q", genreJournalist, rule.name)
	}
}

// TestResolveGenreExplicitJournalist: agent_type:"journalist" resolves to the
// same journalist rule as the default.
func TestResolveGenreExplicitJournalist(t *testing.T) {
	rule, err := resolveGenre(&Story{AgentType: "journalist"})
	if err != nil {
		t.Fatalf("expected agent_type:'journalist' to resolve, got: %v", err)
	}
	if rule.name != genreJournalist {
		t.Errorf("expected genre %q, got %q", genreJournalist, rule.name)
	}
}

// TestResolveGenreMarketResearch: agent_type:"market-research" resolves to a rule
// that requires payload (the structural mirror of the schema's allOf branch).
func TestResolveGenreMarketResearch(t *testing.T) {
	rule, err := resolveGenre(&Story{AgentType: "market-research"})
	if err != nil {
		t.Fatalf("expected agent_type:'market-research' to resolve, got: %v", err)
	}
	if rule.name != genreMarketResearch {
		t.Errorf("expected genre %q, got %q", genreMarketResearch, rule.name)
	}
	if !rule.payloadRequired {
		t.Error("expected market-research rule to require a payload")
	}
	// It shares the genre-neutral base envelope (same backing slice).
	if !reflect.DeepEqual(rule.requiredTopLevel, baseRequiredTopLevel) {
		t.Errorf("expected market-research to share baseRequiredTopLevel, got %v", rule.requiredTopLevel)
	}
}

// TestEnforceGenreMarketResearchPayload: a market-research bundle missing payload
// is rejected; one carrying a non-empty payload is accepted (mirrors the
// journalist no-op assertions, but exercising the payloadRequired gate).
func TestEnforceGenreMarketResearchPayload(t *testing.T) {
	rule := genreTable[genreMarketResearch]
	base := map[string]json.RawMessage{}
	for _, f := range baseRequiredTopLevel {
		base[f] = json.RawMessage(`null`)
	}
	// Missing payload -> rejected, error cites payload.
	errs := enforceGenre(rule, base)
	if len(errs) == 0 {
		t.Fatal("expected market-research without payload to be rejected, got none")
	}
	if !contains(errs[0], "payload") {
		t.Errorf("expected error to mention 'payload', got: %v", errs)
	}
	// With a non-empty payload -> accepted.
	withPayload := map[string]json.RawMessage{"payload": json.RawMessage(`{"as_of":"x"}`)}
	for k, v := range base {
		withPayload[k] = v
	}
	if errs := enforceGenre(rule, withPayload); len(errs) != 0 {
		t.Fatalf("expected market-research with payload to be accepted, got: %v", errs)
	}
}

// TestResolveGenreUnknownErrors is the defense-in-depth guard: a Story struct
// built directly (bypassing the JSON-Schema enum) with an unregistered genre is
// rejected by resolveGenre, even though Bundle() would normally never reach this
// branch because the schema enum rejects unknown agent_type first.
func TestResolveGenreUnknownErrors(t *testing.T) {
	_, err := resolveGenre(&Story{AgentType: "wizard"})
	if err == nil {
		t.Fatal("expected an unknown genre to be rejected by resolveGenre, got nil")
	}
	if !contains(err.Error(), "wizard") {
		t.Errorf("expected error to mention the unknown genre 'wizard', got: %v", err)
	}
}

// TestEnforceGenreJournalistIsNoop: for journalist, enforceGenre never reports
// errors when the schema-required fields are present (they always are for a
// schema-valid bundle) and reports nothing about forbidden fields (none).
func TestEnforceGenreJournalistIsNoop(t *testing.T) {
	rule := genreTable[genreJournalist]
	top := map[string]json.RawMessage{}
	for _, f := range journalistRequiredTopLevel {
		top[f] = json.RawMessage(`null`)
	}
	if errs := enforceGenre(rule, top); len(errs) != 0 {
		t.Fatalf("expected journalist enforcement to be a no-op, got: %v", errs)
	}
}

// TestEnforceGenreReportsMissingRequired: the enforcer flags a missing required
// top-level field (exercising the mechanism via a synthetic missing field).
func TestEnforceGenreReportsMissingRequired(t *testing.T) {
	rule := genreTable[genreJournalist]
	top := map[string]json.RawMessage{}
	for _, f := range journalistRequiredTopLevel {
		top[f] = json.RawMessage(`null`)
	}
	delete(top, "title")
	errs := enforceGenre(rule, top)
	if len(errs) == 0 {
		t.Fatal("expected a missing required field to be reported, got none")
	}
	if !contains(errs[0], "title") {
		t.Errorf("expected error to mention missing 'title', got: %v", errs)
	}
}

// TestEnforceGenreReportsForbidden: the enforcer flags a forbidden top-level
// field (exercising the mechanism via a synthetic rule, since journalist forbids
// nothing today).
func TestEnforceGenreReportsForbidden(t *testing.T) {
	rule := genreRule{
		name:              "synthetic",
		requiredTopLevel:  nil,
		forbiddenTopLevel: []string{"articles"},
	}
	top := map[string]json.RawMessage{"articles": json.RawMessage(`[]`)}
	errs := enforceGenre(rule, top)
	if len(errs) == 0 {
		t.Fatal("expected a forbidden field to be reported, got none")
	}
	if !contains(errs[0], "articles") {
		t.Errorf("expected error to mention forbidden 'articles', got: %v", errs)
	}
}

// TestEnforceGenrePayloadRequired: a synthetic genre that requires payload flags
// its absence (journalist does not require payload — this exercises the branch).
func TestEnforceGenrePayloadRequired(t *testing.T) {
	rule := genreRule{name: "synthetic", payloadRequired: true}
	if errs := enforceGenre(rule, map[string]json.RawMessage{}); len(errs) == 0 {
		t.Fatal("expected missing required payload to be reported, got none")
	}
	// Present-but-null still counts as missing.
	if errs := enforceGenre(rule, map[string]json.RawMessage{"payload": json.RawMessage(`null`)}); len(errs) == 0 {
		t.Fatal("expected null payload to count as missing, got none")
	}
	// A real payload satisfies the requirement.
	if errs := enforceGenre(rule, map[string]json.RawMessage{"payload": json.RawMessage(`{"k":1}`)}); len(errs) != 0 {
		t.Fatalf("expected a non-empty payload to satisfy the requirement, got: %v", errs)
	}
}

// TestJournalistRequiredMirrorsSchema pins the journalist required-field slice
// equal to the JSON Schema's top-level `required` array. If the schema's
// required list changes, this test fails so the genre table can't silently
// drift from the canonical source of truth.
func TestJournalistRequiredMirrorsSchema(t *testing.T) {
	data, err := os.ReadFile(embeddedSchemaPath)
	if err != nil {
		t.Fatalf("read embedded schema: %v", err)
	}
	var doc struct {
		Required []string `json:"required"`
	}
	if err := json.Unmarshal(data, &doc); err != nil {
		t.Fatalf("unmarshal schema: %v", err)
	}
	if !reflect.DeepEqual(doc.Required, journalistRequiredTopLevel) {
		t.Errorf("journalistRequiredTopLevel drifted from schema top-level required:\n schema: %v\n  genre: %v",
			doc.Required, journalistRequiredTopLevel)
	}
}
