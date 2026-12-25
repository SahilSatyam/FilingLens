#!/usr/bin/env bash
# M1 verification queries (checks 2, 3, 5). Prints raw output. usage: scripts/m1_checks.sh [fingerprint|status|spans|units]
set -euo pipefail
cd "$(dirname "$0")/.."
PGB="$PWD/.venv/lib/python3.12/site-packages/pgserver/pginstall/bin"
Q() { "$PGB/psql" -h 127.0.0.1 -U filinglens filinglens "$@"; }

case "${1:-}" in
  status)
    Q -c "SELECT ticker, fiscal_year, accession, status, left(coalesce(review_reason,''),70) AS review_reason FROM filings ORDER BY ticker, fiscal_year"
    ;;
  fingerprint)
    Q -Atc "SELECT 'filings='||(SELECT count(*) FROM filings)||' sections='||(SELECT count(*) FROM sections)||' chunks='||(SELECT count(*) FROM chunks)||' embeddings='||(SELECT count(*) FROM embeddings)||' dead_letters='||(SELECT count(*) FROM dead_letters)"
    Q -Atc "SELECT 'chunk_hash_md5='||md5(string_agg(chunk_hash, '' ORDER BY chunk_hash)) FROM chunks"
    Q -Atc "SELECT 'filings_rowstate_md5='||md5(string_agg(accession||status||coalesce(text_sha256,'')||coalesce(chunker_version,'')||updated_at::text, '' ORDER BY accession)) FROM filings"
    Q -Atc "SELECT 'chunk_rows_md5='||md5(string_agg(chunk_id::text||chunk_hash||start_char||end_char, '' ORDER BY chunk_id)) FROM chunks"
    ;;
  spans)
    Q -c "SELECT count(*) AS chunks_outside_their_item FROM chunks c JOIN sections s USING (section_id) WHERE c.start_char < s.start_char OR c.end_char > s.end_char"
    Q -c "SELECT count(*) AS chunks_whose_section_filing_differs FROM chunks c JOIN sections s USING (section_id) WHERE s.filing_id <> c.filing_id"
    ;;
  units)
    Q -c "SELECT count(*) FILTER (WHERE units IS NOT NULL) AS table_chunks_with_units, count(*) FILTER (WHERE units IS NULL) AS table_chunks_units_null, count(*) AS table_chunks FROM chunks WHERE kind IN ('table','table_part')"
    Q -c "SELECT f.ticker, f.fiscal_year, count(*) FILTER (WHERE c.units IS NULL) AS units_null, count(*) AS table_chunks FROM chunks c JOIN filings f USING (filing_id) WHERE c.kind IN ('table','table_part') GROUP BY 1,2 ORDER BY 1,2"
    ;;
  *) echo "unknown command" >&2; exit 2 ;;
esac
