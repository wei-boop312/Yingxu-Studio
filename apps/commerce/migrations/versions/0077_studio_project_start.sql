CREATE TABLE app.studio_project_starts (
 id uuid PRIMARY KEY, user_id uuid NOT NULL,
 request_hash text NOT NULL CHECK(request_hash ~ '^[0-9a-f]{64}$'),
 project_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(user_id,id), FOREIGN KEY(user_id,project_id) REFERENCES app.studio_projects(user_id,id)
);
ALTER TABLE app.studio_project_starts ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.studio_project_starts FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant ON app.studio_project_starts TO app_api,app_readonly
 USING(user_id=NULLIF(current_setting('app.user_id',true),'')::uuid)
 WITH CHECK(user_id=NULLIF(current_setting('app.user_id',true),'')::uuid);
GRANT SELECT,INSERT ON app.studio_project_starts TO app_api;
GRANT SELECT ON app.studio_project_starts TO app_readonly;
CREATE TRIGGER immutable_studio BEFORE UPDATE OR DELETE ON app.studio_project_starts
 FOR EACH ROW EXECUTE FUNCTION app.reject_mutation();
