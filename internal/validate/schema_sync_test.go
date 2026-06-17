package validate

import (
	"bytes"
	"os"
	"testing"
)

// rootSchemaPath is the canonical story schema at the repo root. The copy next to
// this test (story.schema.json) is embedded into the Go validator via //go:embed
// and must stay byte-identical to the root file.
const rootSchemaPath = "../../schema/story.schema.json"

const embeddedSchemaPath = "story.schema.json"

// TestSchemaFilesByteIdentical guards against drift between the canonical root
// schema and the embedded copy. The root file's wording is canonical; if this
// test fails, re-sync the embedded copy from the root file so both paths match
// byte-for-byte.
func TestSchemaFilesByteIdentical(t *testing.T) {
	root, err := os.ReadFile(rootSchemaPath)
	if err != nil {
		t.Fatalf("read root schema %s: %v", rootSchemaPath, err)
	}
	embedded, err := os.ReadFile(embeddedSchemaPath)
	if err != nil {
		t.Fatalf("read embedded schema %s: %v", embeddedSchemaPath, err)
	}

	if bytes.Equal(root, embedded) {
		return
	}

	if len(root) != len(embedded) {
		t.Fatalf("schema files differ in length: %s has %d bytes, %s has %d bytes — re-sync the embedded copy from the root (canonical) file",
			rootSchemaPath, len(root), embeddedSchemaPath, len(embedded))
	}

	for i := range root {
		if root[i] != embedded[i] {
			t.Fatalf("schema files differ at byte offset %d (root=%q embedded=%q) — re-sync %s from the root (canonical) file %s",
				i, root[i], embedded[i], embeddedSchemaPath, rootSchemaPath)
		}
	}
}
