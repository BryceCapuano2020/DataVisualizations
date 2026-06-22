// Package validate handles JSON Schema validation and cross-field business rules
// for Story bundles.
package validate

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"strings"

	"github.com/santhosh-tekuri/jsonschema/v6"
)

//go:embed story.schema.json
var schemaBytes []byte

var compiled *jsonschema.Schema

// SchemaBytes returns a copy of the embedded JSON Schema this binary enforces.
// It returns a copy so callers cannot mutate the package's embedded bytes; the
// result is byte-identical to what Bundle validates against, which lets tooling
// (e.g. dry-run) validate against the running binary's actual schema.
func SchemaBytes() []byte {
	out := make([]byte, len(schemaBytes))
	copy(out, schemaBytes)
	return out
}

const schemaURL = "https://dataviz.local/schema/story.schema.json"

func init() {
	c := jsonschema.NewCompiler()
	// Decode the embedded schema bytes into a generic map and register it.
	var schemaDoc any
	if err := json.Unmarshal(schemaBytes, &schemaDoc); err != nil {
		panic(fmt.Sprintf("validate: unmarshal schema: %v", err))
	}
	if err := c.AddResource(schemaURL, schemaDoc); err != nil {
		panic(fmt.Sprintf("validate: add schema resource: %v", err))
	}
	var err error
	compiled, err = c.Compile(schemaURL)
	if err != nil {
		panic(fmt.Sprintf("validate: compile schema: %v", err))
	}
}

// Story is the minimal Go struct we decode to run cross-field checks.
// The canonical source-of-truth is the JSON Schema; we don't replicate every field.
type Story struct {
	Slug        string    `json:"slug"`
	Title       string    `json:"title"`
	Dek         string    `json:"dek"`
	NarrativeMD string    `json:"narrative_md"`
	TopicTags   []string  `json:"topic_tags"`
	Status      string    `json:"status"`
	PublishedAt *string   `json:"published_at"`
	Datasets    []Dataset `json:"datasets"`
	Visuals     []Visual  `json:"visuals"`
	// Articles is the OPTIONAL journalism-specific narrative envelope. A
	// non-journalist bundle may omit it entirely (nil); no cross-field rule
	// requires it. The data-integrity rules below are independent of it.
	Articles []Article `json:"articles,omitempty"`
	// AgentType / Payload are the genre-permissive extension points. AgentType
	// absent means "journalist" (the default). Payload is a deliberately-loose
	// genre-specific object. Both are carried through so the platform can read
	// them; neither relaxes any data-integrity rule.
	AgentType string          `json:"agent_type,omitempty"`
	Payload   json.RawMessage `json:"payload,omitempty"`
}

// Dataset mirrors the schema Dataset definition (fields we need for validation).
type Dataset struct {
	ID              string   `json:"id"`
	Columns         []Column `json:"columns"`
	Rows            []any    `json:"rows"`
	SourceURL       string   `json:"source_url"`
	Publisher       string   `json:"publisher"`
	License         string   `json:"license"`
	RetrievedAt     string   `json:"retrieved_at"`
	MethodologyNote string   `json:"methodology_note"`
	DerivedFrom     []string `json:"derived_from"`
}

// Column mirrors a dataset column descriptor.
type Column struct {
	Name string `json:"name"`
	Type string `json:"type"`
	Unit string `json:"unit,omitempty"`
}

// Visual mirrors the schema Visual definition.
//
// Callout/Annotations/Stats are OPTIONAL presentation fields. They live OUTSIDE
// vega_lite, which is what exempts annotations from the rule-(2) encoding
// column-name check: encodingFields/transformOutputs only ever receive
// vis.VegaLite, so annotation coordinates (which are literal data-space values,
// not column references) are never run through the column existence check. Their
// only validation is the lightweight structural check below.
type Visual struct {
	ID          string         `json:"id"`
	DatasetID   string         `json:"dataset_id"`
	Caption     string         `json:"caption"`
	VegaLite    map[string]any `json:"vega_lite"`
	Title       string         `json:"title,omitempty"`
	Provenance  *Provenance    `json:"provenance,omitempty"`
	Callout     *Callout       `json:"callout,omitempty"`
	Annotations []Annotation   `json:"annotations,omitempty"`
	Stats       *Stats         `json:"stats,omitempty"`
}

// Provenance is the optional per-chart reader-auditability record: the dataset
// columns the visual encodes and the contributing row count. Columns must
// resolve to real dataset columns or transform outputs; n must not exceed the
// rows shipped in the visual's dataset. Validated only when present.
type Provenance struct {
	Columns []string `json:"columns"`
	N       int      `json:"n"`
}

// Callout is the optional big-number key stat shown alongside a chart. JSON
// Schema already enforces required value/label; no extra Go check is needed.
type Callout struct {
	Value    string `json:"value"`
	Label    string `json:"label"`
	Sublabel string `json:"sublabel,omitempty"`
}

// Annotation is one declarative annotation composed as an extra Vega layer. Its
// coordinate fields hold LITERAL data-space values (number or string), never
// dataset column names — hence the exemption from the encoding column check.
type Annotation struct {
	Type  string `json:"type"`
	Text  string `json:"text,omitempty"`
	Label string `json:"label,omitempty"`
	// X/Y/Value/Start/End are raw so we can accept either number or string
	// literals and check only presence structurally.
	X     *json.RawMessage `json:"x,omitempty"`
	Y     *json.RawMessage `json:"y,omitempty"`
	Value *json.RawMessage `json:"value,omitempty"`
	Start *json.RawMessage `json:"start,omitempty"`
	End   *json.RawMessage `json:"end,omitempty"`
}

// Stats is the descriptive-statistics honesty badge for relational charts.
type Stats struct {
	Relationship string   `json:"relationship"`
	PearsonR     *float64 `json:"pearson_r,omitempty"`
	N            *int     `json:"n,omitempty"`
	CILow        *float64 `json:"ci_low,omitempty"`
	CIHigh       *float64 `json:"ci_high,omitempty"`
	// Robustness is EITHER the certified leave-one-out object OR a legacy
	// free-text note (see the Stats.robustness oneOf in story.schema.json).
	// Held raw so the strict decoder accepts both shapes; the JSON-Schema
	// oneOf is the authoritative shape validator.
	Robustness json.RawMessage `json:"robustness,omitempty"`
}

// allowedAnnotationTypes is the closed vocabulary of annotation kinds. Kept in
// sync with the Annotation oneOf in story.schema.json.
var allowedAnnotationTypes = map[string]struct{}{
	"point":       {},
	"x-threshold": {},
	"y-threshold": {},
	"x-band":      {},
	"y-band":      {},
}

// Article mirrors the schema Article definition.
type Article struct {
	Title       string `json:"title"`
	URL         string `json:"url"`
	Publisher   string `json:"publisher"`
	PublishedAt string `json:"published_at"`
}

// ValidationError collects one or more human-readable validation failures.
type ValidationError struct {
	Errors []string
}

func (e *ValidationError) Error() string {
	return "validation failed: " + strings.Join(e.Errors, "; ")
}

// Bundle validates the raw JSON bundle against the JSON Schema and then
// enforces the out-of-band cross-field rules documented in schema $comment.
// Returns nil on success, *ValidationError on failure.
func Bundle(raw json.RawMessage) (*Story, error) {
	// 1. JSON Schema validation.
	var v any
	if err := json.Unmarshal(raw, &v); err != nil {
		return nil, &ValidationError{Errors: []string{"invalid JSON: " + err.Error()}}
	}
	if err := compiled.Validate(v); err != nil {
		var ve *jsonschema.ValidationError
		if ok := isValidationError(err, &ve); ok {
			return nil, &ValidationError{Errors: flattenErrors(ve)}
		}
		return nil, &ValidationError{Errors: []string{err.Error()}}
	}

	// 2. Decode to Go struct for cross-field checks.
	var story Story
	if err := json.Unmarshal(raw, &story); err != nil {
		return nil, &ValidationError{Errors: []string{"decode error: " + err.Error()}}
	}

	// 3. Cross-field rule (1): every Visual.dataset_id must resolve to a Dataset.id.
	datasetIDs := make(map[string]*Dataset, len(story.Datasets))
	for i := range story.Datasets {
		datasetIDs[story.Datasets[i].ID] = &story.Datasets[i]
	}

	var errs []string

	// 3b. Cross-field rule (4): derived_from ids must resolve to other datasets in
	// this story (not self), and a derived dataset must explain its derivation.
	for i := range story.Datasets {
		ds := &story.Datasets[i]
		if len(ds.DerivedFrom) == 0 {
			continue
		}
		if strings.TrimSpace(ds.MethodologyNote) == "" {
			errs = append(errs, fmt.Sprintf(
				"dataset %q sets derived_from but has no methodology_note describing the derivation",
				ds.ID,
			))
		}
		for _, parentID := range ds.DerivedFrom {
			if parentID == ds.ID {
				errs = append(errs, fmt.Sprintf(
					"dataset %q lists itself in derived_from", ds.ID,
				))
				continue
			}
			if _, ok := datasetIDs[parentID]; !ok {
				errs = append(errs, fmt.Sprintf(
					"dataset %q derived_from references %q which does not exist in this story",
					ds.ID, parentID,
				))
			}
		}
	}

	for _, vis := range story.Visuals {
		ds, ok := datasetIDs[vis.DatasetID]
		if !ok {
			errs = append(errs, fmt.Sprintf(
				"visual %q references dataset_id %q which does not exist in this story",
				vis.ID, vis.DatasetID,
			))
			continue
		}

		// 4. Cross-field rule (2): every field referenced in an encoding (at any
		// nesting depth — layers, facets, concatenations) must exist either as a
		// column in the dataset OR as a field synthesized by a vega_lite transform
		// (e.g. calculate/fold/aggregate/lookup 'as' outputs).
		allowed := make(map[string]struct{}, len(ds.Columns))
		for _, col := range ds.Columns {
			allowed[col.Name] = struct{}{}
		}
		for name := range transformOutputs(vis.VegaLite) {
			allowed[name] = struct{}{}
		}
		for _, fieldName := range encodingFields(vis.VegaLite) {
			if _, exists := allowed[fieldName]; !exists {
				errs = append(errs, fmt.Sprintf(
					"visual %q encoding references field %q which is not a column in dataset %q nor produced by a transform (columns: %s)",
					vis.ID, fieldName, ds.ID, joinColumnNames(ds.Columns),
				))
			}
		}

		// 5. Presentation fields (optional). Annotations are validated
		// STRUCTURALLY only — never through the column-name check above, since
		// their coordinates are literal data-space values, not column refs.
		errs = append(errs, validateAnnotations(vis)...)
		// 6. Stats honesty badge (optional): bound pearson_r, require n > 0.
		errs = append(errs, validateStats(vis)...)
		// 7b. Title + provenance (optional, per-chart auditability). Reuses the
		// `allowed` set built above (dataset columns ∪ transform outputs) so a
		// provenance column resolves by exactly the same rule (2) check, and
		// caps provenance.n at the rows shipped in the visual's dataset.
		errs = append(errs, validateTitleProvenance(vis, ds, allowed)...)
	}

	// 7. Genre-aware enforcement. Runs AFTER schema + cross-field passes. Resolve
	// the genre (agent_type, else journalist) and apply its top-level contract.
	// For journalist this is a no-op — every required field is already guaranteed
	// by the schema's top-level `required` and nothing is forbidden — so it can
	// never reject a bundle the schema accepted. The unknown-genre branch is
	// defense-in-depth (the agent_type enum already rejects unknowns upstream).
	rule, gerr := resolveGenre(&story)
	if gerr != nil {
		errs = append(errs, gerr.Error())
	} else {
		var top map[string]json.RawMessage
		if err := json.Unmarshal(raw, &top); err != nil {
			return nil, &ValidationError{Errors: []string{"decode error: " + err.Error()}}
		}
		errs = append(errs, enforceGenre(rule, top)...)
	}

	if len(errs) > 0 {
		return nil, &ValidationError{Errors: errs}
	}
	return &story, nil
}

// validateAnnotations runs the lightweight structural check on a visual's
// optional annotations: the type must be in the closed vocabulary and the keys
// required for that type must be present. It deliberately does NOT check that any
// coordinate value matches a dataset column — annotation x/y/value/start/end are
// literal data-space values and are exempt from the rule-(2) column-name check.
func validateAnnotations(vis Visual) []string {
	var errs []string
	for i, a := range vis.Annotations {
		if _, ok := allowedAnnotationTypes[a.Type]; !ok {
			errs = append(errs, fmt.Sprintf(
				"visual %q annotation[%d] has unknown type %q (allowed: point, x-threshold, y-threshold, x-band, y-band)",
				vis.ID, i, a.Type,
			))
			continue
		}
		var missing []string
		switch a.Type {
		case "point":
			if a.X == nil {
				missing = append(missing, "x")
			}
			if a.Y == nil {
				missing = append(missing, "y")
			}
			if strings.TrimSpace(a.Text) == "" {
				missing = append(missing, "text")
			}
		case "x-threshold", "y-threshold":
			if a.Value == nil {
				missing = append(missing, "value")
			}
		case "x-band", "y-band":
			if a.Start == nil {
				missing = append(missing, "start")
			}
			if a.End == nil {
				missing = append(missing, "end")
			}
		}
		if len(missing) > 0 {
			errs = append(errs, fmt.Sprintf(
				"visual %q annotation[%d] of type %q is missing required key(s): %s",
				vis.ID, i, a.Type, strings.Join(missing, ", "),
			))
		}
	}
	return errs
}

// validateStats runs the lightweight honesty-badge checks on a visual's optional
// stats: pearson_r (when present) must lie in [-1, 1] and n (when present) must
// be a positive integer. It asserts nothing about causation.
func validateStats(vis Visual) []string {
	if vis.Stats == nil {
		return nil
	}
	var errs []string
	s := vis.Stats
	if s.PearsonR != nil && (*s.PearsonR < -1 || *s.PearsonR > 1) {
		errs = append(errs, fmt.Sprintf(
			"visual %q stats.pearson_r %g is outside [-1, 1]", vis.ID, *s.PearsonR,
		))
	}
	if s.N != nil && *s.N < 1 {
		errs = append(errs, fmt.Sprintf(
			"visual %q stats.n %d must be a positive integer", vis.ID, *s.N,
		))
	}
	return errs
}

// validateTitleProvenance runs the optional per-chart auditability checks. Both
// fields are OPTIONAL: this is a no-op for a visual that carries neither.
//   - title (when present) must be non-empty / non-whitespace.
//   - provenance.columns (when present) — every entry must resolve via the SAME
//     allowed set used by rule (2): a real column of the visual's dataset OR a
//     vega_lite transform output. `allowed` is passed in from the caller so the
//     resolution logic is shared, not reimplemented.
//   - provenance.n must not exceed the rows shipped in the visual's dataset.
func validateTitleProvenance(vis Visual, ds *Dataset, allowed map[string]struct{}) []string {
	var errs []string
	if vis.Title != "" && strings.TrimSpace(vis.Title) == "" {
		errs = append(errs, fmt.Sprintf(
			"visual %q title must be non-empty / non-whitespace when present", vis.ID,
		))
	}
	if vis.Provenance == nil {
		return errs
	}
	p := vis.Provenance
	for _, col := range p.Columns {
		if _, exists := allowed[col]; !exists {
			errs = append(errs, fmt.Sprintf(
				"visual %q provenance.columns references %q which is not a column in dataset %q nor produced by a transform (columns: %s)",
				vis.ID, col, ds.ID, joinColumnNames(ds.Columns),
			))
		}
	}
	if shipped := len(ds.Rows); p.N > shipped {
		errs = append(errs, fmt.Sprintf(
			"visual %q provenance.n %d exceeds the %d row(s) shipped in dataset %q",
			vis.ID, p.N, shipped, ds.ID,
		))
	}
	return errs
}

// encodingFields extracts every "field" value referenced by an encoding anywhere
// in a vega_lite spec. It walks the whole spec tree so that layered (layer[]),
// faceted (facet/spec), repeated, and concatenated (h/v/concat) views are all
// covered — not just a single top-level encoding block. It deliberately does NOT
// collect "field" values inside transform blocks, since those may reference
// fields of foreign lookup data rather than this dataset's columns.
func encodingFields(spec map[string]any) []string {
	var fields []string
	collectEncodingFields(spec, &fields)
	return fields
}

func collectEncodingFields(node any, out *[]string) {
	switch n := node.(type) {
	case map[string]any:
		for key, val := range n {
			switch key {
			case "transform":
				// Skip: transform field refs are handled by transformOutputs and
				// may point at foreign data, not this dataset's columns.
				continue
			case "encoding", "facet":
				// A channel definition map, or the facet operator's channel(s).
				collectChannelFields(val, out)
			default:
				collectEncodingFields(val, out)
			}
		}
	case []any:
		for _, item := range n {
			collectEncodingFields(item, out)
		}
	}
}

// collectChannelFields pulls field names out of an encoding block (a map of
// channel -> definition), the facet operator (which may be a single channel def
// or a {row, column} map), and tooltip arrays of {field,...} objects.
func collectChannelFields(node any, out *[]string) {
	switch n := node.(type) {
	case map[string]any:
		if f, ok := n["field"].(string); ok && f != "" {
			*out = append(*out, f)
		}
		// Recurse into nested channel defs (e.g. facet {row:{field}, column:{field}}
		// or any channel whose value is itself a channel map).
		for key, val := range n {
			if key == "field" {
				continue
			}
			collectChannelFields(val, out)
		}
	case []any:
		// tooltip / detail are often arrays of {field, type, title} objects.
		for _, item := range n {
			collectChannelFields(item, out)
		}
	}
}

// transformOutputs returns the set of field names synthesized by vega_lite
// transforms anywhere in the spec. These are legitimate encoding targets even
// though they are not columns of the source dataset. Handles the common
// output-producing transforms: calculate/aggregate/joinaggregate/window/bin/
// timeUnit (via "as"), fold (default ["key","value"] when no "as"), and lookup
// (the looked-up "from.fields", or "as").
func transformOutputs(spec map[string]any) map[string]struct{} {
	set := make(map[string]struct{})
	collectTransformOutputs(spec, set)
	return set
}

func collectTransformOutputs(node any, set map[string]struct{}) {
	switch n := node.(type) {
	case map[string]any:
		if steps, ok := n["transform"].([]any); ok {
			for _, s := range steps {
				step, ok := s.(map[string]any)
				if !ok {
					continue
				}
				addTransformStepOutputs(step, set)
			}
		}
		for _, val := range n {
			collectTransformOutputs(val, set)
		}
	case []any:
		for _, item := range n {
			collectTransformOutputs(item, set)
		}
	}
}

func addTransformStepOutputs(step map[string]any, set map[string]struct{}) {
	// "as" may be a string (calculate, single-output) or an array (fold, regression…).
	switch as := step["as"].(type) {
	case string:
		if as != "" {
			set[as] = struct{}{}
		}
	case []any:
		for _, a := range as {
			if s, ok := a.(string); ok && s != "" {
				set[s] = struct{}{}
			}
		}
	}
	// aggregate/joinaggregate/window carry per-output "as" inside an array of ops.
	for _, opKey := range []string{"aggregate", "joinaggregate", "window"} {
		if ops, ok := step[opKey].([]any); ok {
			for _, o := range ops {
				if op, ok := o.(map[string]any); ok {
					if a, ok := op["as"].(string); ok && a != "" {
						set[a] = struct{}{}
					}
				}
			}
		}
	}
	// fold without an explicit "as" produces the default "key"/"value" fields.
	if _, isFold := step["fold"]; isFold {
		if _, hasAs := step["as"]; !hasAs {
			set["key"] = struct{}{}
			set["value"] = struct{}{}
		}
	}
	// lookup brings in fields from foreign data, named by "as" (handled above) or
	// by the looked-up "from.fields".
	if from, ok := step["from"].(map[string]any); ok {
		if fields, ok := from["fields"].([]any); ok {
			for _, f := range fields {
				if s, ok := f.(string); ok && s != "" {
					set[s] = struct{}{}
				}
			}
		}
	}
}

func joinColumnNames(cols []Column) string {
	names := make([]string, len(cols))
	for i, c := range cols {
		names[i] = c.Name
	}
	return strings.Join(names, ", ")
}

// isValidationError asserts the error chain to *jsonschema.ValidationError.
func isValidationError(err error, out **jsonschema.ValidationError) bool {
	ve, ok := err.(*jsonschema.ValidationError)
	if ok {
		*out = ve
	}
	return ok
}

// flattenErrors converts a nested jsonschema.ValidationError tree into a flat
// slice of human-readable strings.
func flattenErrors(ve *jsonschema.ValidationError) []string {
	var msgs []string
	// Leaf nodes (no Causes) carry the actual error message via ErrorKind.
	if ve.ErrorKind != nil && len(ve.Causes) == 0 {
		loc := "/" + strings.Join(ve.InstanceLocation, "/")
		msgs = append(msgs, loc+": "+ve.Error())
	}
	for _, cause := range ve.Causes {
		msgs = append(msgs, flattenErrors(cause)...)
	}
	// If nothing from the tree produced messages, fall back to the top-level Error().
	if len(msgs) == 0 {
		msgs = append(msgs, ve.Error())
	}
	return msgs
}
