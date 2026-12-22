from django.db import migrations


def create_index(apps, schema_editor):
    """PostgreSQL only: GIN index backing full-text search over extracted text."""
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(
        "CREATE INDEX IF NOT EXISTS documents_text_fts_idx ON documents_document "
        "USING GIN (to_tsvector('english'::regconfig, COALESCE(extracted_text, '')))"
    )


def drop_index(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP INDEX IF EXISTS documents_text_fts_idx")


class Migration(migrations.Migration):
    dependencies = [("documents", "0001_initial")]
    operations = [migrations.RunPython(create_index, drop_index)]
