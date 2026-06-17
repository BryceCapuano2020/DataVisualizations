package validate

import (
	"encoding/json"
	"os"
	"testing"
)

// consultingPayload returns a minimal well-formed ConsultingPayload (prose +
// one recommendation) suitable for stamping onto baseStory().
func consultingPayload() map[string]any {
	return map[string]any{
		"prose": "An engagement narrative framing the recommendation set.",
		"recommendations": []any{
			map[string]any{
				"title":  "Sequence by residual burden",
				"detail": "Allocate the first tranche where the marginal return is steepest.",
			},
		},
	}
}

// consultingStory is baseStory() stamped as a consulting bundle with a valid
// payload — the in-memory analogue of schema/examples/consulting-story.json.
func consultingStory() map[string]any {
	m := baseStory()
	delete(m, "articles") // journalist-only narrative field; consulting omits it
	m["agent_type"] = "consulting"
	m["payload"] = consultingPayload()
	return m
}

// TestConsultingExampleValidates: the shipped consulting example bundle passes
// both JSON-Schema validation (incl. the consulting allOf if/then narrowing
// payload to ConsultingPayload) and the cross-field/genre passes.
func TestConsultingExampleValidates(t *testing.T) {
	data, err := os.ReadFile("../../schema/examples/consulting-story.json")
	if err != nil {
		t.Fatalf("read consulting-story.json: %v", err)
	}
	story, err := Bundle(data)
	if err != nil {
		t.Fatalf("expected the consulting example to validate, got: %v", err)
	}
	if story.AgentType != "consulting" {
		t.Errorf("expected agent_type 'consulting', got %q", story.AgentType)
	}
	if len(story.Payload) == 0 {
		t.Error("expected the consulting payload to round-trip onto the Story struct")
	}
}

// TestConsultingBundleValidates: an in-memory consulting bundle with a valid
// payload validates — agent_type:"consulting" is now an accepted enum value and
// its payload matches ConsultingPayload.
func TestConsultingBundleValidates(t *testing.T) {
	if err := mustValidate(t, consultingStory()); err != nil {
		t.Fatalf("expected a valid consulting bundle to validate, got: %v", err)
	}
}

// TestConsultingMissingPayloadFails: a consulting bundle WITHOUT a payload is
// rejected — the consulting allOf block makes payload required for consulting
// only (journalist/absent stays unaffected).
func TestConsultingMissingPayloadFails(t *testing.T) {
	m := consultingStory()
	delete(m, "payload")
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected a consulting bundle missing payload to be rejected, got nil")
	}
}

// TestConsultingMalformedPayloadFails: a consulting bundle whose payload violates
// ConsultingPayload (a recommendation missing `detail`) is rejected by the $ref'd
// strict sub-schema.
func TestConsultingMalformedPayloadFails(t *testing.T) {
	m := consultingStory()
	payload := consultingPayload()
	recs := payload["recommendations"].([]any)
	delete(recs[0].(map[string]any), "detail") // recommendation missing required detail
	m["payload"] = payload
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected a consulting bundle with a malformed payload to be rejected, got nil")
	}
}

// TestConsultingEmptyRecommendationsFails: ConsultingPayload requires minItems:1 —
// an empty recommendations array is rejected.
func TestConsultingEmptyRecommendationsFails(t *testing.T) {
	m := consultingStory()
	payload := consultingPayload()
	payload["recommendations"] = []any{}
	m["payload"] = payload
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected a consulting bundle with empty recommendations to be rejected, got nil")
	}
}

// TestConsultingPayloadRejectsUnknownProperty: ConsultingPayload is
// additionalProperties:false — an unknown payload key is rejected (the consulting
// $ref narrows the otherwise-loose generic payload object).
func TestConsultingPayloadRejectsUnknownProperty(t *testing.T) {
	m := consultingStory()
	payload := consultingPayload()
	payload["bogus_field"] = true
	m["payload"] = payload
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected an unknown ConsultingPayload property to be rejected, got nil")
	}
}

// TestJournalistPayloadStaysLoose: the consulting $ref must NOT leak onto other
// genres — a journalist bundle with an arbitrary loose payload still validates
// (journalist's payload stays the generic object).
func TestJournalistPayloadStaysLoose(t *testing.T) {
	m := baseStory()
	m["agent_type"] = "journalist"
	m["payload"] = map[string]any{"anything": []any{1, 2, 3}, "goes": "here"}
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected a journalist loose payload to still validate, got: %v", err)
	}
}

// TestResolveGenreConsulting: resolveGenre("consulting") returns the consulting
// rule with payloadRequired true (defense-in-depth alongside the schema).
func TestResolveGenreConsulting(t *testing.T) {
	rule, err := resolveGenre(&Story{AgentType: "consulting"})
	if err != nil {
		t.Fatalf("expected agent_type:'consulting' to resolve, got: %v", err)
	}
	if rule.name != genreConsulting {
		t.Errorf("expected genre %q, got %q", genreConsulting, rule.name)
	}
	if !rule.payloadRequired {
		t.Error("expected the consulting rule to require a payload")
	}
}

// TestConsultingSharesBaseEnvelope: the consulting and journalist rules reference
// the SAME shared base required-envelope slice (single source of truth, not a
// duplicated literal).
func TestConsultingSharesBaseEnvelope(t *testing.T) {
	j := genreTable[genreJournalist]
	c := genreTable[genreConsulting]
	jb, _ := json.Marshal(j.requiredTopLevel)
	cb, _ := json.Marshal(c.requiredTopLevel)
	if string(jb) != string(cb) {
		t.Errorf("expected consulting and journalist to share the base envelope:\n journalist: %s\n consulting: %s", jb, cb)
	}
}
