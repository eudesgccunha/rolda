-- Labels written from a simulator's ground truth have their own source, so
-- an export of human labels never contains them.
ALTER TABLE labels DROP CONSTRAINT IF EXISTS labels_source_check;
ALTER TABLE labels ADD CONSTRAINT labels_source_check
    CHECK (source IN ('human', 'judge', 'simulator'));
