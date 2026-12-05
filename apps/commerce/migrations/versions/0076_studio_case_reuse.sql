ALTER TABLE app.studio_projects ADD COLUMN source_case_id uuid;
ALTER TABLE app.studio_projects ADD CONSTRAINT studio_source_case_tenant
 FOREIGN KEY(user_id,source_case_id) REFERENCES app.studio_cases(user_id,id);

CREATE TABLE app.studio_case_feedback (
 id uuid PRIMARY KEY, user_id uuid NOT NULL, case_id uuid NOT NULL,
 source text NOT NULL CHECK(length(source) BETWEEN 1 AND 1000),
 period_start date NOT NULL, period_end date NOT NULL CHECK(period_end>=period_start),
 counts jsonb NOT NULL CHECK(jsonb_typeof(counts)='object'),
 created_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(user_id,case_id) REFERENCES app.studio_cases(user_id,id)
);
ALTER TABLE app.studio_case_feedback ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.studio_case_feedback FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant ON app.studio_case_feedback
 USING(user_id=NULLIF(current_setting('app.user_id',true),'')::uuid)
 WITH CHECK(user_id=NULLIF(current_setting('app.user_id',true),'')::uuid);
GRANT SELECT,INSERT ON app.studio_case_feedback TO app_api;
GRANT SELECT ON app.studio_case_feedback TO app_readonly;
CREATE TRIGGER immutable_studio BEFORE UPDATE OR DELETE ON app.studio_case_feedback
 FOR EACH ROW EXECUTE FUNCTION app.reject_mutation();
CREATE INDEX studio_feedback_case ON app.studio_case_feedback(user_id,case_id,created_at DESC,id DESC);
