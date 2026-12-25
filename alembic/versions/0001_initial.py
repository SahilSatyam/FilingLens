"""initial schema: filings, sections, chunks, embeddings, dead_letters, llm_calls, eval tables

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

STATEMENTS = [
    "CREATE EXTENSION IF NOT EXISTS vector",
    """
    CREATE TABLE filings (
      filing_id       BIGSERIAL PRIMARY KEY,
      accession       TEXT NOT NULL UNIQUE,
      cik             TEXT NOT NULL,
      ticker          TEXT NOT NULL,
      company         TEXT NOT NULL,
      fiscal_year     INT  NOT NULL,
      period_end      DATE NOT NULL,
      raw_path        TEXT NOT NULL,
      text_sha256     TEXT,
      status          TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','downloaded','chunked','embedded','indexed','failed',
                          'needs_review')),
      status_reason   TEXT,
      review_reason   TEXT,
      chunker_version TEXT,
      updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE sections (
      section_id BIGSERIAL PRIMARY KEY,
      filing_id  BIGINT NOT NULL REFERENCES filings ON DELETE CASCADE,
      item       TEXT NOT NULL,
      title      TEXT,
      start_char INT NOT NULL,
      end_char   INT NOT NULL,
      UNIQUE (filing_id, item)
    )
    """,
    """
    CREATE TABLE chunks (
      chunk_id     BIGSERIAL PRIMARY KEY,
      chunk_hash   TEXT NOT NULL UNIQUE,
      filing_id    BIGINT NOT NULL REFERENCES filings ON DELETE CASCADE,
      section_id   BIGINT NOT NULL REFERENCES sections ON DELETE CASCADE,
      ordinal      INT NOT NULL,
      kind         TEXT NOT NULL CHECK (kind IN ('prose','table','table_part')),
      heading_path TEXT[] NOT NULL,
      text         TEXT NOT NULL,
      embed_text   TEXT NOT NULL,
      start_char   INT NOT NULL,
      end_char     INT NOT NULL,
      units        TEXT,
      is_toc       BOOLEAN NOT NULL DEFAULT false,
      chunker_version TEXT NOT NULL,
      tsv          TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', embed_text)) STORED
    )
    """,
    "CREATE INDEX chunks_tsv_gin ON chunks USING gin (tsv)",
    "CREATE INDEX chunks_filing_ix ON chunks (filing_id, section_id)",
    """
    CREATE TABLE embeddings (
      chunk_id BIGINT NOT NULL REFERENCES chunks ON DELETE CASCADE,
      model_id TEXT   NOT NULL,
      vec      vector(384) NOT NULL,
      PRIMARY KEY (chunk_id, model_id)
    )
    """,
    """
    CREATE TABLE dead_letters (
      id         BIGSERIAL PRIMARY KEY,
      filing_id  BIGINT REFERENCES filings,
      task       TEXT NOT NULL,
      error_class TEXT NOT NULL,
      error      TEXT NOT NULL,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE eval_runs (
      run_id            TEXT PRIMARY KEY,
      tier              TEXT NOT NULL CHECK (tier IN ('A','B')),
      dataset_hash      TEXT NOT NULL,
      retriever_version TEXT NOT NULL,
      git_sha           TEXT NOT NULL,
      seed              INT NOT NULL,
      metrics           JSONB NOT NULL,
      passed            BOOLEAN NOT NULL,
      created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE eval_results (
      run_id      TEXT REFERENCES eval_runs ON DELETE CASCADE,
      question_id TEXT NOT NULL,
      split       TEXT NOT NULL CHECK (split IN ('dev','test')),
      retrieved_chunk_ids BIGINT[] NOT NULL,
      hit_at_5 BOOLEAN, hit_at_10 BOOLEAN, reciprocal_rank REAL,
      answer JSONB, verdicts JSONB,
      PRIMARY KEY (run_id, question_id)
    )
    """,
    """
    CREATE TABLE llm_calls (
      call_id        BIGSERIAL PRIMARY KEY,
      ts             TIMESTAMPTZ NOT NULL DEFAULT now(),
      purpose        TEXT NOT NULL CHECK (purpose IN ('generate','judge','draft_question')),
      model          TEXT NOT NULL,
      prompt_hash    TEXT NOT NULL,
      prompt_version TEXT,
      tokens_in INT, tokens_out INT, latency_ms INT,
      status         TEXT NOT NULL,
      cost_usd       NUMERIC(10,6),
      run_id         TEXT,
      trace_id       TEXT NOT NULL
    )
    """,
]

TABLES = [
    "llm_calls",
    "eval_results",
    "eval_runs",
    "dead_letters",
    "embeddings",
    "chunks",
    "sections",
    "filings",
]


def upgrade() -> None:
    for stmt in STATEMENTS:
        op.execute(stmt)


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
