-- Human reviews of traces that no rule flagged. A review says whether the
-- trace is clean or hides a failure the rules missed. One review per trace.
-- These rows feed the control set and the replay set.
CREATE TABLE IF NOT EXISTS trace_reviews (
    trace_id    text        PRIMARY KEY,
    verdict     text        NOT NULL
                CHECK (verdict IN ('clean', 'missed_failure')),
    reviewer    text        NOT NULL,
    reviewed_at timestamptz NOT NULL
);
