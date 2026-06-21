package validate

import (
	"encoding/json"
	"os"
	"testing"
)

const examplePath = "../../schema/examples/example-story.json"

func loadExample(t *testing.T) json.RawMessage {
	t.Helper()
	data, err := os.ReadFile(examplePath)
	if err != nil {
		t.Fatalf("read example-story.json: %v", err)
	}
	return data
}

// TestExampleStoryPassesValidation ensures the canonical example story satisfies
// both JSON Schema constraints and the cross-field business rules.
func TestExampleStoryPassesValidation(t *testing.T) {
	raw := loadExample(t)
	story, err := Bundle(raw)
	if err != nil {
		t.Fatalf("expected no error, got: %v", err)
	}
	if story.Slug != "global-child-mortality-decline" {
		t.Errorf("unexpected slug: %q", story.Slug)
	}
}

// TestMissingDatasetIDFails ensures a visual referencing a non-existent dataset_id
// is rejected with a clear error.
func TestMissingDatasetIDFails(t *testing.T) {
	raw := loadExample(t)

	var m map[string]any
	if err := json.Unmarshal(raw, &m); err != nil {
		t.Fatal(err)
	}

	// Corrupt the first visual's dataset_id to something that doesn't exist.
	visuals := m["visuals"].([]any)
	firstVisual := visuals[0].(map[string]any)
	firstVisual["dataset_id"] = "nonexistent-dataset"
	visuals[0] = firstVisual
	m["visuals"] = visuals

	modified, err := json.Marshal(m)
	if err != nil {
		t.Fatal(err)
	}

	_, err = Bundle(modified)
	if err == nil {
		t.Fatal("expected validation error for missing dataset_id, got nil")
	}
	ve, ok := err.(*ValidationError)
	if !ok {
		t.Fatalf("expected *ValidationError, got %T: %v", err, err)
	}
	if len(ve.Errors) == 0 {
		t.Fatal("expected at least one error message")
	}
	// The error should mention the missing dataset id.
	found := false
	for _, msg := range ve.Errors {
		if contains(msg, "nonexistent-dataset") {
			found = true
			break
		}
	}
	if !found {
		t.Errorf("error message should mention 'nonexistent-dataset', got: %v", ve.Errors)
	}
}

// TestInvalidFieldInEncodingFails ensures a visual whose vega_lite encoding
// references a column that doesn't exist in the dataset is rejected.
func TestInvalidFieldInEncodingFails(t *testing.T) {
	raw := loadExample(t)

	var m map[string]any
	if err := json.Unmarshal(raw, &m); err != nil {
		t.Fatal(err)
	}

	// Inject a bad field name into the first visual's encoding.
	visuals := m["visuals"].([]any)
	firstVisual := visuals[0].(map[string]any)
	vegaLite := firstVisual["vega_lite"].(map[string]any)
	encoding := vegaLite["encoding"].(map[string]any)
	xChan := encoding["x"].(map[string]any)
	xChan["field"] = "does_not_exist"
	encoding["x"] = xChan
	vegaLite["encoding"] = encoding
	firstVisual["vega_lite"] = vegaLite
	visuals[0] = firstVisual
	m["visuals"] = visuals

	modified, err := json.Marshal(m)
	if err != nil {
		t.Fatal(err)
	}

	_, err = Bundle(modified)
	if err == nil {
		t.Fatal("expected validation error for bad encoding field, got nil")
	}
	ve, ok := err.(*ValidationError)
	if !ok {
		t.Fatalf("expected *ValidationError, got %T: %v", err, err)
	}
	found := false
	for _, msg := range ve.Errors {
		if contains(msg, "does_not_exist") {
			found = true
			break
		}
	}
	if !found {
		t.Errorf("error should mention 'does_not_exist', got: %v", ve.Errors)
	}
}

// TestMissingRequiredFieldFails ensures JSON Schema catches a missing required field.
func TestMissingRequiredFieldFails(t *testing.T) {
	raw := loadExample(t)

	var m map[string]any
	if err := json.Unmarshal(raw, &m); err != nil {
		t.Fatal(err)
	}
	// Remove required field "title".
	delete(m, "title")
	modified, _ := json.Marshal(m)

	_, err := Bundle(modified)
	if err == nil {
		t.Fatal("expected validation error for missing title, got nil")
	}
}

// --- Phase 1: multi-dimensional / cross-dataset comparison rules ---

// baseStory returns a minimal valid story map that callers can mutate. It has
// two simple sourced datasets and one bar visual referencing the first.
func baseStory() map[string]any {
	ds := func(id string, cols []map[string]any, rows []map[string]any) map[string]any {
		return map[string]any{
			"id":           id,
			"columns":      toAnySlice(cols),
			"rows":         toAnySlice(rows),
			"source_url":   "https://example.org/" + id,
			"publisher":    "Example",
			"license":      "CC BY 4.0",
			"retrieved_at": "2026-06-14T00:00:00Z",
		}
	}
	return map[string]any{
		"slug":         "comparison-test",
		"title":        "Comparison Test",
		"dek":          "A test story.",
		"topic_tags":   []any{"test"},
		"status":       "draft",
		"published_at": nil,
		"datasets": []any{
			ds("a", []map[string]any{{"name": "country", "type": "string"}, {"name": "x", "type": "number"}},
				[]map[string]any{{"country": "FR", "x": 1.0}}),
			ds("b", []map[string]any{{"name": "country", "type": "string"}, {"name": "y", "type": "number"}},
				[]map[string]any{{"country": "FR", "y": 2.0}}),
		},
		"visuals": []any{
			map[string]any{
				"id": "v1", "dataset_id": "a", "caption": "cap",
				"title":      "Country x at a glance",
				"provenance": map[string]any{"columns": []any{"country", "x"}, "n": 1},
				"vega_lite": map[string]any{
					"mark":     "bar",
					"encoding": map[string]any{"x": map[string]any{"field": "country"}, "y": map[string]any{"field": "x"}},
				},
			},
		},
		"articles": []any{},
	}
}

func toAnySlice[T any](in []T) []any {
	out := make([]any, len(in))
	for i, v := range in {
		out[i] = v
	}
	return out
}

func mustValidate(t *testing.T, m map[string]any) error {
	t.Helper()
	raw, err := json.Marshal(m)
	if err != nil {
		t.Fatal(err)
	}
	_, err = Bundle(raw)
	return err
}

// TestDerivedDatasetValid: a derived dataset whose parents resolve and which has
// a methodology_note passes.
func TestDerivedDatasetValid(t *testing.T) {
	m := baseStory()
	datasets := m["datasets"].([]any)
	derived := map[string]any{
		"id": "joined",
		"columns": []any{
			map[string]any{"name": "country", "type": "string"},
			map[string]any{"name": "x", "type": "number"},
			map[string]any{"name": "y", "type": "number"},
		},
		"rows":             []any{map[string]any{"country": "FR", "x": 1.0, "y": 2.0}},
		"source_url":       "https://example.org/a",
		"publisher":        "Example (joined)",
		"license":          "CC BY 4.0",
		"retrieved_at":     "2026-06-14T00:00:00Z",
		"methodology_note": "Inner-joined a and b on country.",
		"derived_from":     []any{"a", "b"},
	}
	m["datasets"] = append(datasets, derived)
	// A bubble scatter over the joined dataset.
	m["visuals"] = append(m["visuals"].([]any), map[string]any{
		"id": "v2", "dataset_id": "joined", "caption": "cap",
		"title":      "x versus y",
		"provenance": map[string]any{"columns": []any{"x", "y"}, "n": 1},
		"vega_lite": map[string]any{
			"mark": "point",
			"encoding": map[string]any{
				"x": map[string]any{"field": "x"},
				"y": map[string]any{"field": "y"},
			},
		},
	})
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected valid derived dataset, got: %v", err)
	}
}

// TestDerivedFromUnresolvedFails: a derived_from id that doesn't exist is rejected.
func TestDerivedFromUnresolvedFails(t *testing.T) {
	m := baseStory()
	datasets := m["datasets"].([]any)
	datasets[0].(map[string]any)["derived_from"] = []any{"ghost"}
	datasets[0].(map[string]any)["methodology_note"] = "note"
	m["datasets"] = datasets
	err := mustValidate(t, m)
	if err == nil || !contains(err.Error(), "ghost") {
		t.Fatalf("expected error mentioning 'ghost', got: %v", err)
	}
}

// TestDerivedFromMissingMethodologyFails: derived_from without methodology_note is rejected.
func TestDerivedFromMissingMethodologyFails(t *testing.T) {
	m := baseStory()
	datasets := m["datasets"].([]any)
	datasets[0].(map[string]any)["derived_from"] = []any{"b"}
	m["datasets"] = datasets
	err := mustValidate(t, m)
	if err == nil || !contains(err.Error(), "methodology_note") {
		t.Fatalf("expected error mentioning 'methodology_note', got: %v", err)
	}
}

// TestDerivedFromSelfReferenceFails: a dataset can't derive from itself.
func TestDerivedFromSelfReferenceFails(t *testing.T) {
	m := baseStory()
	datasets := m["datasets"].([]any)
	datasets[0].(map[string]any)["derived_from"] = []any{"a"}
	datasets[0].(map[string]any)["methodology_note"] = "note"
	m["datasets"] = datasets
	err := mustValidate(t, m)
	if err == nil || !contains(err.Error(), "itself") {
		t.Fatalf("expected self-reference error, got: %v", err)
	}
}

// TestNestedLayerEncodingValidated: a bad field inside a layer[].encoding is caught.
func TestNestedLayerEncodingValidated(t *testing.T) {
	m := baseStory()
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["vega_lite"] = map[string]any{
		"layer": []any{
			map[string]any{
				"mark":     "line",
				"encoding": map[string]any{"x": map[string]any{"field": "country"}, "y": map[string]any{"field": "nope"}},
			},
		},
	}
	m["visuals"] = visuals
	err := mustValidate(t, m)
	if err == nil || !contains(err.Error(), "nope") {
		t.Fatalf("expected nested-layer field error mentioning 'nope', got: %v", err)
	}
}

// TestTransformOutputFieldAllowed: a field produced by a calculate/fold transform
// is a legal encoding target even though it's not a column.
func TestTransformOutputFieldAllowed(t *testing.T) {
	m := baseStory()
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["vega_lite"] = map[string]any{
		"transform": []any{
			map[string]any{"fold": []any{"x"}, "as": []any{"metric", "amount"}},
		},
		"mark": "bar",
		"encoding": map[string]any{
			"x":     map[string]any{"field": "country"},
			"y":     map[string]any{"field": "amount"},
			"color": map[string]any{"field": "metric"},
		},
	}
	m["visuals"] = visuals
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected transform-produced fields to be allowed, got: %v", err)
	}
}

// TestChoroplethLookupFieldAllowed: a geoshape map whose top-level data is the
// geometry and whose color/tooltip fields are pulled in via a lookup's
// from.fields validates — the field need not be a column of the geometry, the
// lookup output makes it legal. This is the Phase 2 map contract.
func TestChoroplethLookupFieldAllowed(t *testing.T) {
	m := baseStory()
	// dataset "a" has columns country, x. Treat "country" as the join key and
	// "x" as the value looked up onto the geometry.
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["vega_lite"] = map[string]any{
		"mark":       "geoshape",
		"projection": map[string]any{"type": "albersUsa"},
		"data": map[string]any{
			"url":    "https://cdn.jsdelivr.net/npm/us-atlas@3/states-10m.json",
			"format": map[string]any{"type": "topojson", "feature": "states"},
		},
		"transform": []any{
			map[string]any{
				"lookup": "id",
				"from": map[string]any{
					"data":   map[string]any{"name": "source"},
					"key":    "country",
					"fields": []any{"x", "country"},
				},
			},
		},
		"encoding": map[string]any{
			"color":   map[string]any{"field": "x", "type": "quantitative"},
			"tooltip": []any{map[string]any{"field": "country"}, map[string]any{"field": "x"}},
		},
	}
	m["visuals"] = visuals
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected choropleth lookup fields to be allowed, got: %v", err)
	}
}

// TestChoroplethUnknownColorFieldFails: a geoshape color field that is neither a
// column nor produced by the lookup is still rejected — the map path doesn't
// loosen the field-existence guarantee.
func TestChoroplethUnknownColorFieldFails(t *testing.T) {
	m := baseStory()
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["vega_lite"] = map[string]any{
		"mark": "geoshape",
		"data": map[string]any{
			"url":    "https://cdn.jsdelivr.net/npm/us-atlas@3/states-10m.json",
			"format": map[string]any{"type": "topojson", "feature": "states"},
		},
		"transform": []any{
			map[string]any{
				"lookup": "id",
				"from": map[string]any{
					"data":   map[string]any{"name": "source"},
					"key":    "country",
					"fields": []any{"x"},
				},
			},
		},
		"encoding": map[string]any{
			"color": map[string]any{"field": "missing_metric", "type": "quantitative"},
		},
	}
	m["visuals"] = visuals
	err := mustValidate(t, m)
	if err == nil || !contains(err.Error(), "missing_metric") {
		t.Fatalf("expected error mentioning 'missing_metric', got: %v", err)
	}
}

// --- Phase 3: optional presentation fields (finding/expectation/callout/annotations/stats) ---

// TestAnnotatedExamplePassesValidation: the new annotated example exercising all
// the optional presentation fields validates cleanly.
func TestAnnotatedExamplePassesValidation(t *testing.T) {
	data, err := os.ReadFile("../../schema/examples/example-story-annotated.json")
	if err != nil {
		t.Fatalf("read example-story-annotated.json: %v", err)
	}
	if _, err := Bundle(data); err != nil {
		t.Fatalf("expected annotated example to validate, got: %v", err)
	}
}

// TestAnnotationLiteralValuesExemptFromColumnCheck: an annotation whose
// coordinate happens to equal nothing in the dataset still validates — its
// literal values are never run through the encoding column-name check.
func TestAnnotationLiteralValuesExemptFromColumnCheck(t *testing.T) {
	m := baseStory()
	visuals := m["visuals"].([]any)
	// "not_a_column" would fail the column check if it were an encoding field.
	visuals[0].(map[string]any)["annotations"] = []any{
		map[string]any{"type": "point", "x": "not_a_column", "y": 42.0, "text": "label"},
		map[string]any{"type": "x-threshold", "value": 7.0, "label": "line"},
		map[string]any{"type": "y-band", "start": 1.0, "end": 9.0},
	}
	m["visuals"] = visuals
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected literal annotation values to be exempt, got: %v", err)
	}
}

// TestAnnotationMissingRequiredKeyFails: a point annotation without its required
// "text" key is rejected by the structural check.
func TestAnnotationMissingRequiredKeyFails(t *testing.T) {
	m := baseStory()
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["annotations"] = []any{
		map[string]any{"type": "point", "x": 1.0, "y": 2.0},
	}
	m["visuals"] = visuals
	err := mustValidate(t, m)
	if err == nil || !contains(err.Error(), "text") {
		t.Fatalf("expected missing-key error mentioning 'text', got: %v", err)
	}
}

// TestAnnotationUnknownTypeFails: an annotation type outside the vocabulary is rejected.
func TestAnnotationUnknownTypeFails(t *testing.T) {
	m := baseStory()
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["annotations"] = []any{
		map[string]any{"type": "circle", "x": 1.0, "y": 2.0, "text": "x"},
	}
	m["visuals"] = visuals
	err := mustValidate(t, m)
	if err == nil {
		t.Fatal("expected error for unknown annotation type, got nil")
	}
}

// TestStatsPearsonOutOfRangeFails: pearson_r outside [-1,1] is rejected.
func TestStatsPearsonOutOfRangeFails(t *testing.T) {
	m := baseStory()
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["stats"] = map[string]any{
		"relationship": "correlation",
		"pearson_r":    1.5,
	}
	m["visuals"] = visuals
	err := mustValidate(t, m)
	if err == nil {
		t.Fatal("expected error for pearson_r out of range, got nil")
	}
}

// TestStatsNonPositiveNFails: n <= 0 is rejected.
func TestStatsNonPositiveNFails(t *testing.T) {
	m := baseStory()
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["stats"] = map[string]any{
		"relationship": "correlation",
		"n":            0,
	}
	m["visuals"] = visuals
	err := mustValidate(t, m)
	if err == nil {
		t.Fatal("expected error for non-positive n, got nil")
	}
}

// TestCalloutAndStatsValid: a well-formed callout + stats badge validates.
func TestCalloutAndStatsValid(t *testing.T) {
	m := baseStory()
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["callout"] = map[string]any{
		"value": "3x", "label": "higher", "sublabel": "vs baseline",
	}
	visuals[0].(map[string]any)["stats"] = map[string]any{
		"relationship": "correlation", "pearson_r": -0.5, "n": 100, "robustness": "log-x ok",
	}
	m["finding"] = "X is 3x Y."
	m["expectation"] = "Readers expect X and Y to be equal."
	m["visuals"] = visuals
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected valid callout/stats/finding, got: %v", err)
	}
}

// --- Title + provenance (optional per-chart auditability) ---

// TestTitleAndProvenanceValid: a visual carrying a non-empty title and a
// provenance whose columns all resolve and whose n is within the shipped rows
// validates. Dataset "a" has columns {country, x} and ships 1 row.
func TestTitleAndProvenanceValid(t *testing.T) {
	m := baseStory()
	v := m["visuals"].([]any)[0].(map[string]any)
	v["title"] = "Country X leads"
	v["provenance"] = map[string]any{
		"columns": []any{"country", "x"},
		"n":       1,
	}
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected valid title+provenance, got: %v", err)
	}
}

// TestEmptyTitleFails: a whitespace-only title (passes JSON Schema minLength but
// is semantically empty) is rejected by the cross-field check.
func TestEmptyTitleFails(t *testing.T) {
	m := baseStory()
	v := m["visuals"].([]any)[0].(map[string]any)
	v["title"] = "   "
	err := mustValidate(t, m)
	if err == nil {
		t.Fatal("expected error for whitespace-only title, got nil")
	}
	if !containsAny(err, "title") {
		t.Errorf("error should mention title, got: %v", err)
	}
}

// TestProvenanceUnknownColumnFails: a provenance column that is neither a dataset
// column nor a transform output is rejected via the shared rule-(2) allowed set.
func TestProvenanceUnknownColumnFails(t *testing.T) {
	m := baseStory()
	v := m["visuals"].([]any)[0].(map[string]any)
	v["provenance"] = map[string]any{
		"columns": []any{"country", "not_a_column"},
		"n":       1,
	}
	err := mustValidate(t, m)
	if err == nil {
		t.Fatal("expected error for unknown provenance column, got nil")
	}
	if !containsAny(err, "not_a_column") {
		t.Errorf("error should mention not_a_column, got: %v", err)
	}
}

// TestProvenanceNExceedsRowsFails: provenance.n greater than the rows shipped in
// the dataset is rejected. Dataset "a" ships 1 row.
func TestProvenanceNExceedsRowsFails(t *testing.T) {
	m := baseStory()
	v := m["visuals"].([]any)[0].(map[string]any)
	v["provenance"] = map[string]any{
		"columns": []any{"country"},
		"n":       5,
	}
	err := mustValidate(t, m)
	if err == nil {
		t.Fatal("expected error for provenance.n exceeding shipped rows, got nil")
	}
	if !containsAny(err, "exceeds") {
		t.Errorf("error should mention exceeds, got: %v", err)
	}
}

// TestMissingTitleOrProvenanceRejected: title and provenance are now REQUIRED on
// every visual. A visual carrying NEITHER (or either one missing) is rejected by
// the JSON Schema `required` set — the capstone guarantee that every published
// chart has a takeaway title and a reader-auditable provenance stamp.
func TestMissingTitleOrProvenanceRejected(t *testing.T) {
	// Both missing.
	m := baseStory()
	v := m["visuals"].([]any)[0].(map[string]any)
	delete(v, "title")
	delete(v, "provenance")
	err := mustValidate(t, m)
	if err == nil {
		t.Fatal("expected a visual missing both title and provenance to be rejected, got nil")
	}
	if !containsAny(err, "title") || !containsAny(err, "provenance") {
		t.Errorf("error should mention both title and provenance, got: %v", err)
	}

	// Only title missing.
	m = baseStory()
	delete(m["visuals"].([]any)[0].(map[string]any), "title")
	if err := mustValidate(t, m); err == nil || !containsAny(err, "title") {
		t.Fatalf("expected a visual missing title to be rejected mentioning title, got: %v", err)
	}

	// Only provenance missing.
	m = baseStory()
	delete(m["visuals"].([]any)[0].(map[string]any), "provenance")
	if err := mustValidate(t, m); err == nil || !containsAny(err, "provenance") {
		t.Fatalf("expected a visual missing provenance to be rejected mentioning provenance, got: %v", err)
	}
}

// containsAny reports whether any message in a *ValidationError contains sub.
func containsAny(err error, sub string) bool {
	ve, ok := err.(*ValidationError)
	if !ok {
		return contains(err.Error(), sub)
	}
	for _, msg := range ve.Errors {
		if contains(msg, sub) {
			return true
		}
	}
	return false
}

// TestBaselineExamplesStillValidate: the pre-existing examples (no new fields)
// must validate unchanged — the additions are backward-compatible.
func TestBaselineExamplesStillValidate(t *testing.T) {
	for _, p := range []string{
		"../../schema/examples/example-story.json",
		"../../schema/examples/map-comparison-story.json",
	} {
		data, err := os.ReadFile(p)
		if err != nil {
			t.Fatalf("read %s: %v", p, err)
		}
		if _, err := Bundle(data); err != nil {
			t.Fatalf("expected %s to still validate, got: %v", p, err)
		}
	}
}

// regressionBadge returns a minimal well-formed regression model badge for tests,
// with an optional `within`/`n_entities` pair to exercise the fixed-effects flag.
func regressionBadge(within bool) map[string]any {
	model := map[string]any{
		"outcome": "y",
		"predictors": []any{
			map[string]any{"name": "x", "beta_std": 0.5, "transform": "raw"},
		},
		"r2": 0.4,
		"n":  100,
	}
	if within {
		model["within"] = true
		model["n_entities"] = 12
	}
	return map[string]any{
		"relationship": "regression", "source_dataset_id": "a", "n": 100, "model": model,
	}
}

// TestWithinModelBadgeValidates: a fixed-effects badge (within:true + n_entities) is an
// additive, backward-compatible model field and must validate.
func TestWithinModelBadgeValidates(t *testing.T) {
	m := baseStory()
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["stats"] = regressionBadge(true)
	m["visuals"] = visuals
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected within:true model badge to validate, got: %v", err)
	}
}

// TestModelStillRejectsUnknownProperty: adding `within` did NOT loosen the model badge —
// additionalProperties:false still rejects an unknown model field.
func TestModelStillRejectsUnknownProperty(t *testing.T) {
	m := baseStory()
	badge := regressionBadge(false)
	badge["model"].(map[string]any)["bogus_field"] = true
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["stats"] = badge
	m["visuals"] = visuals
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected an unknown model property to be rejected, got nil")
	}
}

// decompositionBadge returns a minimal well-formed association-decomposition badge.
func decompositionBadge() map[string]any {
	return map[string]any{
		"relationship":      "decomposition",
		"source_dataset_id": "a",
		"n":                 100,
		"decomposition": map[string]any{
			"outcome":         "y",
			"focal":           map[string]any{"name": "x", "transform": "raw"},
			"adjustors":       []any{map[string]any{"name": "z", "transform": "log", "vif": 1.4}},
			"total_r":         0.6,
			"adjusted_r":      0.2,
			"share_accounted": 0.667,
			"n":               100,
		},
	}
}

// TestDecompositionBadgeValidates: the additive decomposition badge + enum value validate.
func TestDecompositionBadgeValidates(t *testing.T) {
	m := baseStory()
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["stats"] = decompositionBadge()
	m["visuals"] = visuals
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected decomposition badge to validate, got: %v", err)
	}
}

// TestDecompositionRejectsUnknownProperty: additionalProperties:false still bites — adding
// `decomposition` did not loosen the badge.
func TestDecompositionRejectsUnknownProperty(t *testing.T) {
	m := baseStory()
	badge := decompositionBadge()
	badge["decomposition"].(map[string]any)["bogus"] = true
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["stats"] = badge
	m["visuals"] = visuals
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected an unknown decomposition property to be rejected, got nil")
	}
}

// TestDecompositionRequiresFields: a decomposition missing a required field is rejected.
func TestDecompositionRequiresFields(t *testing.T) {
	m := baseStory()
	badge := decompositionBadge()
	delete(badge["decomposition"].(map[string]any), "total_r")
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["stats"] = badge
	m["visuals"] = visuals
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected a decomposition missing total_r to be rejected, got nil")
	}
}

// concentrationBadge returns a minimal well-formed concentration/inequality badge.
func concentrationBadge() map[string]any {
	return map[string]any{
		"relationship":      "concentration",
		"source_dataset_id": "a",
		"n":                 100,
		"concentration": map[string]any{
			"value_column": "y",
			"gini":         0.42,
			"n":            100,
			"top_k":        5,
			"top_k_share":  0.31,
		},
	}
}

// TestConcentrationBadgeValidates: the additive concentration badge + enum value validate.
func TestConcentrationBadgeValidates(t *testing.T) {
	m := baseStory()
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["stats"] = concentrationBadge()
	m["visuals"] = visuals
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected concentration badge to validate, got: %v", err)
	}
}

// TestConcentrationRejectsUnknownProperty: additionalProperties:false still bites — adding
// `concentration` did not loosen the badge.
func TestConcentrationRejectsUnknownProperty(t *testing.T) {
	m := baseStory()
	badge := concentrationBadge()
	badge["concentration"].(map[string]any)["bogus"] = true
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["stats"] = badge
	m["visuals"] = visuals
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected an unknown concentration property to be rejected, got nil")
	}
}

// TestConcentrationRequiresFields: a concentration missing a required field is rejected.
func TestConcentrationRequiresFields(t *testing.T) {
	m := baseStory()
	badge := concentrationBadge()
	delete(badge["concentration"].(map[string]any), "gini")
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["stats"] = badge
	m["visuals"] = visuals
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected a concentration missing gini to be rejected, got nil")
	}
}

// --- Genre-permissive contract: articles optional + agent_type/payload ---

// TestBundleWithoutArticlesValidates proves the loosened contract: a bundle that
// OMITS the journalism-specific `articles` field, carries an `agent_type`, and
// attaches a loose `payload` now validates (it would have failed before, when
// `articles` was a required field). Data-integrity rules still apply.
func TestBundleWithoutArticlesValidates(t *testing.T) {
	m := baseStory()
	delete(m, "articles")
	m["agent_type"] = "journalist"
	m["payload"] = map[string]any{
		"kind":  "consultant-brief",
		"notes": []any{"anything goes here"},
	}
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected a bundle without articles (with agent_type+payload) to validate, got: %v", err)
	}
	// Confirm the round-trip surfaces agent_type for the platform.
	raw, _ := json.Marshal(m)
	story, err := Bundle(raw)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if story.AgentType != "journalist" {
		t.Errorf("expected agent_type 'journalist' to round-trip, got %q", story.AgentType)
	}
	if len(story.Payload) == 0 {
		t.Error("expected payload to round-trip onto the Story struct")
	}
}

// TestBundleWithoutArticlesStillEnforcesIntegrity proves loosening the narrative
// envelope did NOT weaken any data-integrity rule: a bundle that omits articles
// but has an unresolvable visual.dataset_id is STILL rejected.
func TestBundleWithoutArticlesStillEnforcesIntegrity(t *testing.T) {
	m := baseStory()
	delete(m, "articles")
	m["agent_type"] = "journalist"
	visuals := m["visuals"].([]any)
	visuals[0].(map[string]any)["dataset_id"] = "ghost-dataset"
	m["visuals"] = visuals
	err := mustValidate(t, m)
	if err == nil {
		t.Fatal("expected an unresolvable dataset_id to be rejected even without articles, got nil")
	}
	if !contains(err.Error(), "ghost-dataset") {
		t.Errorf("expected error to mention 'ghost-dataset', got: %v", err)
	}
}

// TestUnknownAgentTypeRejected: agent_type is a closed enum — a bogus genre is rejected.
func TestUnknownAgentTypeRejected(t *testing.T) {
	m := baseStory()
	m["agent_type"] = "wizard"
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected an unknown agent_type to be rejected, got nil")
	}
}

// --- Per-genre conditional scaffold (allOf if/then) ---

// TestJournalistAgentTypeValidates: an explicit agent_type:"journalist" matches the
// journalist allOf block, whose `then` is fully permissive — the bundle validates
// exactly as it would without the field.
func TestJournalistAgentTypeValidates(t *testing.T) {
	m := baseStory()
	m["agent_type"] = "journalist"
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected agent_type:'journalist' to validate, got: %v", err)
	}
}

// TestAbsentAgentTypeNoBranchFires: a bundle with NO agent_type fires no allOf
// branch (the `required:[agent_type]` guard makes every `if` false) and resolves
// to the permissive journalist default — it still validates unchanged.
func TestAbsentAgentTypeNoBranchFires(t *testing.T) {
	m := baseStory()
	if _, ok := m["agent_type"]; ok {
		t.Fatal("baseStory unexpectedly carries agent_type")
	}
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected a bundle without agent_type to validate (no branch fires), got: %v", err)
	}
}

// TestUnknownAgentTypeRejectedByEnum: a non-journalist agent_type (e.g.
// "consultant") is rejected by the closed agent_type enum, NOT by the allOf
// scaffold — the if/then blocks never reject unknown genres, the enum does.
func TestUnknownAgentTypeRejectedByEnum(t *testing.T) {
	for _, genre := range []string{"consultant", "data-engineer"} {
		m := baseStory()
		m["agent_type"] = genre
		if err := mustValidate(t, m); err == nil {
			t.Fatalf("expected agent_type:%q to be rejected by the enum, got nil", genre)
		}
	}
}

// TestExampleWithJournalistAgentTypeValidates: an existing example loaded and
// stamped with agent_type:"journalist" still validates — the allOf scaffold is a
// no-op for journalist bundles built from real data.
func TestExampleWithJournalistAgentTypeValidates(t *testing.T) {
	raw := loadExample(t)
	var m map[string]any
	if err := json.Unmarshal(raw, &m); err != nil {
		t.Fatal(err)
	}
	m["agent_type"] = "journalist"
	modified, _ := json.Marshal(m)
	if _, err := Bundle(modified); err != nil {
		t.Fatalf("expected example with agent_type:'journalist' to validate, got: %v", err)
	}
}

// TestJournalistPayloadStaysLoose: the payload extension point stays a loose
// generic object for the journalist (default) genre — a journalist bundle with an
// arbitrary payload still validates. The per-genre allOf scaffold can later narrow
// payload for a specific genre without touching this.
func TestJournalistPayloadStaysLoose(t *testing.T) {
	m := baseStory()
	m["agent_type"] = "journalist"
	m["payload"] = map[string]any{"anything": []any{1, 2, 3}, "goes": "here"}
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected a journalist loose payload to still validate, got: %v", err)
	}
}

// TestBogusTopLevelKeyStillRejected: additionalProperties:false at the top level
// still bites — adding agent_type/payload did not open the object to typos.
func TestBogusTopLevelKeyStillRejected(t *testing.T) {
	m := baseStory()
	m["payloadd"] = map[string]any{"typo": true} // misspelled 'payload'
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected a bogus top-level key to be rejected (additionalProperties:false), got nil")
	}
}

// robustnessObject returns a well-formed certified leave-one-out object.
func robustnessObject() map[string]any {
	return map[string]any{
		"point":                  0.42,
		"n":                      12,
		"max_abs_shift":          0.08,
		"most_influential_index": 3,
		"loo_min":                0.31,
		"loo_max":                0.49,
		"sign_stable":            true,
		"sign_meaningful":        true,
		"method":                 "leave_one_out",
	}
}

// withRobustness attaches a stats block carrying robustness to the first visual.
func withRobustness(robustness any) map[string]any {
	m := baseStory()
	visuals := m["visuals"].([]any)
	v := visuals[0].(map[string]any)
	v["stats"] = map[string]any{
		"relationship": "correlation",
		"robustness":   robustness,
	}
	return m
}

// TestRobustnessObjectValidates: a well-formed leave-one-out OBJECT validates.
func TestRobustnessObjectValidates(t *testing.T) {
	m := withRobustness(robustnessObject())
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected a well-formed robustness object to validate, got: %v", err)
	}
}

// TestRobustnessLooValuesValidates: the object with a loo_values array of
// numbers (including a null) validates.
func TestRobustnessLooValuesValidates(t *testing.T) {
	r := robustnessObject()
	r["loo_values"] = []any{0.31, 0.40, nil, 0.49}
	m := withRobustness(r)
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected robustness with loo_values to validate, got: %v", err)
	}
}

// TestRobustnessLooValuesStringRejected: a string element in loo_values fails
// (items must be number|null).
func TestRobustnessLooValuesStringRejected(t *testing.T) {
	r := robustnessObject()
	r["loo_values"] = []any{0.31, "oops", 0.49}
	m := withRobustness(r)
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected a string element in loo_values to be rejected, got nil")
	}
}

// TestRobustnessMissingRequiredRejected: an object missing a required field fails.
func TestRobustnessMissingRequiredRejected(t *testing.T) {
	r := robustnessObject()
	delete(r, "method")
	m := withRobustness(r)
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected a robustness object missing 'method' to be rejected, got nil")
	}
}

// TestRobustnessStringValidates: a legacy free-text robustness string still
// validates (back-compat).
func TestRobustnessStringValidates(t *testing.T) {
	m := withRobustness("survives drop-top-outlier")
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected a legacy robustness string to validate, got: %v", err)
	}
}

// controlSwapObject returns a well-formed certified control-swap explorer.
func controlSwapObject() map[string]any {
	return map[string]any{
		"outcome": "life_expectancy",
		"focal": map[string]any{
			"field":     "gdp_per_capita",
			"transform": "log",
		},
		"total_r":        0.74,
		"n":              140,
		"base_adjustors": []any{"region"},
		"candidates": []any{
			map[string]any{
				"field":           "health_spending",
				"adjusted_r":      0.41,
				"share_accounted": 0.45,
				"vif":             2.3,
			},
			map[string]any{
				"field":           "education_index",
				"adjusted_r":      0.62,
				"share_accounted": nil,
				"vif":             nil,
			},
		},
	}
}

// withControlSwap attaches a stats block carrying control_swap to the first visual.
func withControlSwap(cs any) map[string]any {
	m := baseStory()
	visuals := m["visuals"].([]any)
	v := visuals[0].(map[string]any)
	v["stats"] = map[string]any{
		"relationship": "decomposition",
		"control_swap": cs,
	}
	return m
}

// TestControlSwapObjectValidates: a well-formed control_swap object validates.
func TestControlSwapObjectValidates(t *testing.T) {
	m := withControlSwap(controlSwapObject())
	if err := mustValidate(t, m); err != nil {
		t.Fatalf("expected a well-formed control_swap object to validate, got: %v", err)
	}
}

// TestControlSwapMissingRequiredRejected: dropping a required top-level field fails.
func TestControlSwapMissingRequiredRejected(t *testing.T) {
	cs := controlSwapObject()
	delete(cs, "total_r")
	m := withControlSwap(cs)
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected a control_swap missing 'total_r' to be rejected, got nil")
	}
}

// TestControlSwapCandidateMissingFieldRejected: a candidate without 'field' fails.
func TestControlSwapCandidateMissingFieldRejected(t *testing.T) {
	cs := controlSwapObject()
	cands := cs["candidates"].([]any)
	cand := cands[0].(map[string]any)
	delete(cand, "field")
	m := withControlSwap(cs)
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected a candidate missing 'field' to be rejected, got nil")
	}
}

// TestControlSwapUnknownPropertyRejected: an extra property fails (additionalProperties:false).
func TestControlSwapUnknownPropertyRejected(t *testing.T) {
	cs := controlSwapObject()
	cs["strongest"] = "health_spending"
	m := withControlSwap(cs)
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected an unknown property on control_swap to be rejected, got nil")
	}
}

// TestControlSwapFocalTransformEnumRejected: a focal transform outside the enum fails.
func TestControlSwapFocalTransformEnumRejected(t *testing.T) {
	cs := controlSwapObject()
	cs["focal"].(map[string]any)["transform"] = "sqrt"
	m := withControlSwap(cs)
	if err := mustValidate(t, m); err == nil {
		t.Fatal("expected a focal transform 'sqrt' (not in enum) to be rejected, got nil")
	}
}

func contains(s, sub string) bool {
	return len(s) >= len(sub) && (s == sub || len(sub) == 0 ||
		func() bool {
			for i := 0; i <= len(s)-len(sub); i++ {
				if s[i:i+len(sub)] == sub {
					return true
				}
			}
			return false
		}())
}
