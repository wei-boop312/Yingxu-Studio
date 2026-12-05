-- 0075 Studio execution core: durable intents, fenced leases, immutable
-- pre-submission basis freezing, private receipts and single-output linkage.
-- Forward-only, isolated database. No host call, no inference, no download.
ALTER TABLE app.studio_projects ADD COLUMN output_spec_revision bigint NOT NULL DEFAULT 1
 CHECK(output_spec_revision>0);

CREATE TABLE app.studio_execution_intents (
 id uuid PRIMARY KEY, user_id uuid NOT NULL, product_id uuid NOT NULL, project_id uuid NOT NULL,
 slot_id uuid NOT NULL, plan_id uuid NOT NULL, source_asset_version_id uuid NOT NULL,
 previous_intent_id uuid,
 target_url text NOT NULL, prompt_id uuid NOT NULL UNIQUE,
 profile_id text NOT NULL, profile_sha256 text NOT NULL CHECK(profile_sha256 ~ '^[0-9a-f]{64}$'),
 execution_kind text NOT NULL CHECK(execution_kind IN ('connection_test','image_inference')),
 status text NOT NULL DEFAULT 'queued'
   CHECK(status IN ('queued','preparing','submitting','submitted','uncertain','succeeded','failed','cancelled')),
 request_hash text NOT NULL CHECK(request_hash ~ '^[0-9a-f]{64}$'), idempotency_key text NOT NULL,
 -- Worker-owned compiled snapshot (workflow/environment/input/target/profile).
 snapshot jsonb NOT NULL DEFAULT '{}'::jsonb,
 -- DB-owned immutable evidence basis, computed from app tables at freeze time.
 -- The worker cannot forge or overwrite it: only ops.advance_studio_intent writes it.
 frozen_basis jsonb NOT NULL DEFAULT '{}'::jsonb, frozen_at timestamptz,
 result jsonb NOT NULL DEFAULT '{}'::jsonb,
 cancel_requested boolean NOT NULL DEFAULT false, submission_started_at timestamptz,
 lease_owner text, lease_until timestamptz, fencing_token bigint NOT NULL DEFAULT 0,
 next_poll_at timestamptz NOT NULL DEFAULT now(),
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(user_id,id), UNIQUE(user_id,project_id,slot_id,id), UNIQUE(user_id,idempotency_key),
 FOREIGN KEY(user_id,product_id,project_id) REFERENCES app.studio_projects(user_id,product_id,id),
 FOREIGN KEY(user_id,project_id,slot_id,plan_id) REFERENCES app.studio_plans(user_id,project_id,slot_id,id),
 FOREIGN KEY(user_id,product_id,source_asset_version_id) REFERENCES app.asset_versions(user_id,product_id,id),
 FOREIGN KEY(user_id,project_id,slot_id,previous_intent_id)
   REFERENCES app.studio_execution_intents(user_id,project_id,slot_id,id)
);
ALTER TABLE app.studio_execution_intents ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.studio_execution_intents FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant ON app.studio_execution_intents TO app_api,app_readonly
 USING(user_id=NULLIF(current_setting('app.user_id',true),'')::uuid)
 WITH CHECK(user_id=NULLIF(current_setting('app.user_id',true),'')::uuid);
CREATE POLICY executor_coordinator ON app.studio_execution_intents TO app_executor USING(true) WITH CHECK(true);
GRANT SELECT,INSERT ON app.studio_execution_intents TO app_api;
GRANT SELECT ON app.studio_execution_intents TO app_readonly;
GRANT SELECT,UPDATE ON app.studio_execution_intents TO app_executor;
CREATE INDEX studio_intent_scan ON app.studio_execution_intents(next_poll_at,created_at)
 WHERE status NOT IN ('succeeded','failed','cancelled');
CREATE INDEX studio_intent_plan ON app.studio_execution_intents(user_id,project_id,slot_id,plan_id);
CREATE UNIQUE INDEX studio_one_active_intent_per_slot
 ON app.studio_execution_intents(user_id,project_id,slot_id)
 WHERE status NOT IN ('succeeded','failed','cancelled');

-- Private, immutable raw receipts. object_key is scoped to this intent/user.
CREATE TABLE app.studio_execution_notes (
 id uuid PRIMARY KEY, user_id uuid NOT NULL, intent_id uuid NOT NULL,
 note text NOT NULL CHECK(length(note) BETWEEN 1 AND 4000),
 observed_status text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(user_id,intent_id) REFERENCES app.studio_execution_intents(user_id,id)
);
ALTER TABLE app.studio_execution_notes ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.studio_execution_notes FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant ON app.studio_execution_notes
 USING(user_id=NULLIF(current_setting('app.user_id',true),'')::uuid)
 WITH CHECK(user_id=NULLIF(current_setting('app.user_id',true),'')::uuid);
GRANT SELECT,INSERT ON app.studio_execution_notes TO app_api;
GRANT SELECT ON app.studio_execution_notes TO app_readonly;
CREATE TRIGGER immutable_studio BEFORE UPDATE OR DELETE ON app.studio_execution_notes
 FOR EACH ROW EXECUTE FUNCTION app.reject_mutation();

CREATE TABLE app.studio_execution_receipts (
 id uuid PRIMARY KEY, user_id uuid NOT NULL, intent_id uuid NOT NULL, kind text NOT NULL,
 bucket text NOT NULL, object_key text NOT NULL, storage_version_id text, sha256 text NOT NULL
   CHECK(sha256 ~ '^[0-9a-f]{64}$'), byte_size bigint NOT NULL CHECK(byte_size>=0), mime text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(intent_id,kind,sha256),
 FOREIGN KEY(user_id,intent_id) REFERENCES app.studio_execution_intents(user_id,id)
);
ALTER TABLE app.studio_execution_receipts ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.studio_execution_receipts FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant ON app.studio_execution_receipts USING(user_id=NULLIF(current_setting('app.user_id',true),'')::uuid)
 WITH CHECK(user_id=NULLIF(current_setting('app.user_id',true),'')::uuid);
GRANT SELECT ON app.studio_execution_receipts TO app_api,app_readonly;
GRANT SELECT,INSERT ON app.studio_execution_receipts TO app_executor;
CREATE TRIGGER immutable_studio BEFORE UPDATE OR DELETE ON app.studio_execution_receipts
 FOR EACH ROW EXECUTE FUNCTION app.reject_mutation();

-- Outputs produced by an execution intent: relax the old task_id-only check and
-- bind exactly one output per intent. Drop the unnamed CHECK defensively.
DO $$
DECLARE c record;
BEGIN
 FOR c IN SELECT conname FROM pg_constraint
          WHERE conrelid='app.studio_outputs'::regclass AND contype='c'
            AND pg_get_constraintdef(oid) LIKE '%task_id IS NOT NULL%' LOOP
  EXECUTE format('ALTER TABLE app.studio_outputs DROP CONSTRAINT %I', c.conname);
 END LOOP;
END $$;
ALTER TABLE app.studio_outputs ADD COLUMN execution_intent_id uuid;
ALTER TABLE app.studio_outputs ADD CONSTRAINT studio_output_execution_scope
 FOREIGN KEY(user_id,project_id,slot_id,execution_intent_id)
 REFERENCES app.studio_execution_intents(user_id,project_id,slot_id,id);
ALTER TABLE app.studio_outputs ADD CONSTRAINT studio_output_comfy_intent
 CHECK(route<>'comfyui' OR task_id IS NOT NULL OR execution_intent_id IS NOT NULL);
CREATE UNIQUE INDEX studio_output_once_per_intent ON app.studio_outputs(execution_intent_id)
 WHERE execution_intent_id IS NOT NULL;
GRANT SELECT ON app.studio_skus,app.studio_slots,app.studio_plans,app.studio_plan_facts,
 app.studio_fact_versions,app.studio_references,app.asset_versions TO app_executor;
GRANT INSERT ON app.studio_outputs TO app_executor;
GRANT UPDATE ON app.studio_slots,app.studio_projects TO app_executor;

-- Reconstruct the DB-owned immutable basis from app tables only. Never trusts a
-- worker-supplied fact/spec/source value.
CREATE FUNCTION ops.studio_frozen_basis(p app.studio_execution_intents) RETURNS jsonb
 LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE pl app.studio_plans; pr app.studio_projects; v app.asset_versions; facts jsonb;
BEGIN
 SELECT * INTO pl FROM app.studio_plans WHERE id=p.plan_id;
 SELECT * INTO pr FROM app.studio_projects WHERE id=p.project_id;
 SELECT * INTO v FROM app.asset_versions WHERE id=p.source_asset_version_id;
 SELECT COALESCE(jsonb_agg(jsonb_build_object('fact_version_id',f.id,'fact_key',f.fact_key,
        'revision',f.revision) ORDER BY f.id),'[]'::jsonb) INTO facts
  FROM app.studio_plan_facts pf JOIN app.studio_fact_versions f ON f.id=pf.fact_version_id
  WHERE pf.plan_id=p.plan_id;
 RETURN jsonb_build_object(
  'plan_id',p.plan_id,'plan_revision',pl.revision,'plan_sha256',pl.sha256,
  'sku_id',pl.sku_id,'slot_id',p.slot_id,'project_id',p.project_id,
  'plan_output_spec',pl.snapshot->'output_spec',
  'output_spec_revision',pr.output_spec_revision,
  'source_asset_version_id',p.source_asset_version_id,'source_sha256',v.sha256,
  'output_spec',pr.output_spec,'facts',facts,
  'target_url',p.target_url,'profile_id',p.profile_id,'profile_sha256',p.profile_sha256,
  'execution_kind',p.execution_kind);
END $$;

-- Return a drift reason, or NULL when the current DB state still matches the
-- frozen basis. Used atomically inside start_submission/complete.
CREATE FUNCTION ops.studio_basis_drift(p app.studio_execution_intents, frozen jsonb) RETURNS text
 LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE current_plan uuid; pl app.studio_plans; pr app.studio_projects; v app.asset_versions;
 facts jsonb; spec jsonb; newer boolean;
BEGIN
 IF frozen IS NULL OR frozen='{}'::jsonb THEN RETURN 'basis_not_frozen'; END IF;
 SELECT id INTO current_plan FROM app.studio_plans WHERE slot_id=p.slot_id ORDER BY revision DESC LIMIT 1;
 IF current_plan IS DISTINCT FROM (frozen->>'plan_id')::uuid THEN RETURN 'plan_revision_changed'; END IF;
 IF EXISTS(SELECT 1 FROM app.studio_slots WHERE id=p.slot_id AND archived) THEN RETURN 'slot_archived'; END IF;
 SELECT * INTO pl FROM app.studio_plans WHERE id=p.plan_id;
 IF pl.revision IS DISTINCT FROM (frozen->>'plan_revision')::bigint
    OR pl.sha256 IS DISTINCT FROM frozen->>'plan_sha256' THEN RETURN 'plan_content_changed'; END IF;
 SELECT COALESCE(jsonb_agg(jsonb_build_object('fact_version_id',f.id,'fact_key',f.fact_key,
        'revision',f.revision) ORDER BY f.id),'[]'::jsonb) INTO facts
  FROM app.studio_plan_facts pf JOIN app.studio_fact_versions f ON f.id=pf.fact_version_id
  WHERE pf.plan_id=p.plan_id;
 IF facts IS DISTINCT FROM (frozen->'facts') THEN RETURN 'fact_version_changed'; END IF;
 SELECT EXISTS(SELECT 1 FROM app.studio_plan_facts pf JOIN app.studio_fact_versions f ON f.id=pf.fact_version_id
   WHERE pf.plan_id=p.plan_id AND EXISTS(SELECT 1 FROM app.studio_fact_versions n
     WHERE n.sku_id=f.sku_id AND n.fact_key=f.fact_key AND n.revision>f.revision)) INTO newer;
 IF newer THEN RETURN 'newer_fact_revision_exists'; END IF;
 SELECT * INTO pr FROM app.studio_projects WHERE id=p.project_id;
 spec:=pr.output_spec;
 IF COALESCE((pl.snapshot->>'output_spec_revision')::bigint,1)<>pr.output_spec_revision
    THEN RETURN 'plan_output_spec_revision_changed'; END IF;
 IF (frozen->>'output_spec_revision')::bigint IS DISTINCT FROM pr.output_spec_revision
    THEN RETURN 'output_spec_revision_changed'; END IF;
 IF pl.snapshot->'output_spec' IS DISTINCT FROM spec THEN RETURN 'plan_output_spec_changed'; END IF;
 IF spec IS DISTINCT FROM (frozen->'output_spec') THEN RETURN 'output_spec_changed'; END IF;
 SELECT * INTO v FROM app.asset_versions WHERE id=p.source_asset_version_id;
 IF v.sha256 IS DISTINCT FROM frozen->>'source_sha256' THEN RETURN 'source_asset_changed'; END IF;
 IF p.target_url IS DISTINCT FROM frozen->>'target_url'
    OR p.profile_sha256 IS DISTINCT FROM frozen->>'profile_sha256' THEN RETURN 'target_profile_changed'; END IF;
 RETURN NULL;
END $$;

CREATE FUNCTION ops.claim_studio_intent(p_id uuid,p_owner text) RETURNS jsonb
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE j app.studio_execution_intents; current_plan uuid; stale boolean;
BEGIN
 IF p_owner IS NULL OR length(p_owner) NOT BETWEEN 1 AND 200 THEN RAISE EXCEPTION 'invalid_owner'; END IF;
 SELECT * INTO j FROM app.studio_execution_intents WHERE (p_id IS NULL OR id=p_id)
  AND status NOT IN ('succeeded','failed','cancelled') AND next_poll_at<=now()
  AND (lease_until IS NULL OR lease_until<now()) ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1;
 IF NOT FOUND THEN RETURN NULL; END IF;
 IF j.status='submitting' THEN j.status:='uncertain'; END IF;
 IF j.status='queued' THEN j.status:='preparing'; END IF;
 UPDATE app.studio_execution_intents SET status=j.status,lease_owner=p_owner,
  lease_until=now()+interval '120 seconds',fencing_token=fencing_token+1,updated_at=now()
  WHERE id=j.id RETURNING * INTO j;
 PERFORM set_config('app.user_id',j.user_id::text,true);
 SELECT id INTO current_plan FROM app.studio_plans WHERE slot_id=j.slot_id ORDER BY revision DESC LIMIT 1;
 stale:=current_plan IS DISTINCT FROM j.plan_id
  OR EXISTS(SELECT 1 FROM app.studio_slots WHERE id=j.slot_id AND archived)
  OR EXISTS(SELECT 1 FROM app.studio_plan_facts pf JOIN app.studio_fact_versions f ON f.id=pf.fact_version_id
     WHERE pf.plan_id=j.plan_id AND EXISTS(SELECT 1 FROM app.studio_fact_versions n
       WHERE n.sku_id=f.sku_id AND n.fact_key=f.fact_key AND n.revision>f.revision));
 RETURN to_jsonb(j)||jsonb_build_object(
  'basis_current',NOT stale,
  'source',(SELECT to_jsonb(v) FROM app.asset_versions v WHERE v.id=j.source_asset_version_id),
  'plan',(SELECT snapshot FROM app.studio_plans WHERE id=j.plan_id),
  'plan_revision',(SELECT revision FROM app.studio_plans WHERE id=j.plan_id),
  'plan_sha256',(SELECT sha256 FROM app.studio_plans WHERE id=j.plan_id));
END $$;

-- freeze / start_submission both re-verify the basis under the intent row lock.
-- start_submission additionally locks the project row, serialising against any
-- concurrent plan/fact/spec write (those paths lock studio_projects first).
CREATE FUNCTION ops.advance_studio_intent(p_id uuid,p_owner text,p_fence bigint,
 p_action text,p_payload jsonb) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE j app.studio_execution_intents; frozen jsonb; drift text;
BEGIN
 -- Set tenant context in THIS transaction, not only in the earlier claim.
 -- Lock in the same SKU/project/intent order as API writes and completion.
 SELECT * INTO j FROM app.studio_execution_intents WHERE id=p_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'stale_studio_lease' USING ERRCODE='55000'; END IF;
 PERFORM set_config('app.user_id',j.user_id::text,true);
 IF p_action IN ('freeze','start_submission') THEN
  PERFORM 1 FROM app.studio_skus WHERE id=(SELECT sku_id FROM app.studio_projects WHERE id=j.project_id) FOR UPDATE;
  PERFORM 1 FROM app.studio_projects WHERE id=j.project_id FOR UPDATE;
 END IF;
 SELECT * INTO j FROM app.studio_execution_intents WHERE id=p_id FOR UPDATE;
 IF NOT FOUND OR p_fence IS NULL OR p_owner IS NULL OR j.lease_until IS NULL
    OR j.fencing_token<>p_fence OR j.lease_owner IS DISTINCT FROM p_owner
    OR j.lease_until<now() OR j.status IN ('succeeded','failed','cancelled') THEN
  RAISE EXCEPTION 'stale_studio_lease' USING ERRCODE='55000'; END IF;
 IF p_action='freeze' THEN
  IF j.status<>'preparing' OR j.submission_started_at IS NOT NULL OR j.cancel_requested
     OR j.frozen_basis<>'{}'::jsonb THEN RAISE EXCEPTION 'invalid_studio_state'; END IF;
  IF p_payload->>'workflow_sha256' IS NULL OR p_payload->>'input_sha256' IS NULL
     OR p_payload->>'execution_kind' IS NULL OR p_payload->>'target_fingerprint' IS NULL
     OR p_payload ? 'frozen_basis' OR p_payload ? 'basis' THEN
   RAISE EXCEPTION 'incomplete_studio_snapshot'; END IF;
  IF p_payload->>'execution_kind'<>j.execution_kind THEN RAISE EXCEPTION 'execution_kind_mismatch'; END IF;
  frozen:=ops.studio_frozen_basis(j);
  IF p_payload->>'input_sha256' IS DISTINCT FROM frozen->>'source_sha256' THEN
   RAISE EXCEPTION 'studio_input_hash_mismatch'; END IF;
  drift:=ops.studio_basis_drift(j,frozen);
  IF drift IS NOT NULL THEN
   UPDATE app.studio_execution_intents SET status='failed',
    result=jsonb_build_object('reason','basis_drift_at_freeze','detail',drift,
      'supplier_cost','unknown','definitive',true),
    lease_owner=NULL,lease_until=NULL,next_poll_at=now(),updated_at=now() WHERE id=p_id;
   RETURN;
  END IF;
  UPDATE app.studio_execution_intents SET snapshot=p_payload,frozen_basis=frozen,
   frozen_at=now(),updated_at=now() WHERE id=p_id;
 ELSIF p_action='start_submission' THEN
  IF j.status<>'preparing' OR j.submission_started_at IS NOT NULL OR j.cancel_requested
     OR j.snapshot='{}'::jsonb OR j.frozen_basis='{}'::jsonb THEN RAISE EXCEPTION 'invalid_studio_state'; END IF;
  -- Serialise with any project-level plan/fact/spec change before the marker.
  PERFORM 1 FROM app.studio_projects WHERE id=j.project_id FOR UPDATE;
  drift:=ops.studio_basis_drift(j,j.frozen_basis);
  IF drift IS NOT NULL THEN
   -- No POST has happened. Close definitively WITHOUT raising: a raised
   -- exception would roll this very UPDATE back and leave a frozen-but-live
   -- intent that can never be re-frozen. The worker re-checks the marker.
   UPDATE app.studio_execution_intents SET status='failed',
    result=jsonb_build_object('reason','basis_drift_before_submission','detail',drift,
      'supplier_cost','unknown','definitive',true),
    lease_owner=NULL,lease_until=NULL,next_poll_at=now(),updated_at=now() WHERE id=p_id;
   RETURN;
  END IF;
  UPDATE app.studio_execution_intents SET status='submitting',submission_started_at=now(),
   updated_at=now() WHERE id=p_id;
 ELSIF p_action='submitted' THEN
  IF j.status NOT IN ('submitting','uncertain') OR j.submission_started_at IS NULL THEN
   RAISE EXCEPTION 'invalid_studio_state'; END IF;
  UPDATE app.studio_execution_intents SET status='submitted',result=p_payload,
   next_poll_at=now(),lease_owner=NULL,lease_until=NULL,updated_at=now() WHERE id=p_id;
 ELSIF p_action IN ('pending','uncertain') THEN
  IF j.submission_started_at IS NULL THEN RAISE EXCEPTION 'submission_marker_required'; END IF;
  UPDATE app.studio_execution_intents SET
   status=CASE WHEN p_action='uncertain' THEN 'uncertain' ELSE j.status END,
   result=p_payload,next_poll_at=now()+interval '3 seconds',
   lease_owner=NULL,lease_until=NULL,updated_at=now() WHERE id=p_id;
 ELSIF p_action IN ('failed','cancelled') THEN
  IF j.submission_started_at IS NOT NULL
     AND COALESCE((p_payload->>'definitive')::boolean,false) IS NOT TRUE THEN
   RAISE EXCEPTION 'unknown_submission_cannot_close'; END IF;
  UPDATE app.studio_execution_intents SET status=p_action,result=p_payload,
   lease_owner=NULL,lease_until=NULL,updated_at=now() WHERE id=p_id;
 ELSE RAISE EXCEPTION 'unknown_studio_action'; END IF;
END $$;

-- Narrow fenced read for the worker; no direct cross-tenant table grants.
CREATE FUNCTION ops.read_studio_intent_state(p_id uuid,p_owner text,p_fence bigint) RETURNS jsonb
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE j app.studio_execution_intents;
BEGIN
 SELECT * INTO j FROM app.studio_execution_intents WHERE id=p_id;
 IF NOT FOUND OR p_owner IS NULL OR p_fence IS NULL
    OR j.fencing_token<>p_fence THEN
  RAISE EXCEPTION 'stale_studio_lease' USING ERRCODE='55000'; END IF;
 -- A definitive drift failure clears its lease; the same fence may read
 -- that terminal decision, but never an active lease owned by another worker.
 IF j.status NOT IN ('succeeded','failed','cancelled') AND
    (j.lease_owner IS DISTINCT FROM p_owner OR j.lease_until IS NULL OR j.lease_until<now()) THEN
  RAISE EXCEPTION 'stale_studio_lease' USING ERRCODE='55000'; END IF;
 RETURN jsonb_build_object('status',j.status,'submission_started_at',j.submission_started_at,
                          'frozen_basis',j.frozen_basis);
END $$;

CREATE FUNCTION app.cancel_studio_intent(p_id uuid) RETURNS jsonb
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE j app.studio_execution_intents; u uuid;
BEGIN
 u:=NULLIF(current_setting('app.user_id',true),'')::uuid;
 SELECT * INTO j FROM app.studio_execution_intents WHERE id=p_id AND user_id=u FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'studio_intent_not_found'; END IF;
 IF j.status NOT IN ('succeeded','failed','cancelled') THEN
  UPDATE app.studio_execution_intents SET cancel_requested=true,
   status=CASE WHEN submission_started_at IS NULL THEN 'cancelled' ELSE status END,
   updated_at=now() WHERE id=p_id RETURNING * INTO j;
 END IF;
 RETURN jsonb_build_object('id',j.id,'status',j.status,'cancel_requested',j.cancel_requested);
END $$;

CREATE FUNCTION ops.append_studio_receipt(p_id uuid,p_kind text,p_bucket text,p_key text,
 p_version text,p_hash text,p_bytes bigint,p_mime text) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE j app.studio_execution_intents;
BEGIN
 SELECT * INTO j FROM app.studio_execution_intents WHERE id=p_id;
 IF NOT FOUND OR p_kind NOT IN ('submission','history','environment','output')
    OR p_hash !~ '^[0-9a-f]{64}$'
    OR p_key NOT LIKE 'studio-execution/'||j.user_id::text||'/'||p_id::text||'/%' THEN
  RAISE EXCEPTION 'invalid_studio_receipt'; END IF;
 PERFORM set_config('app.user_id',j.user_id::text,true);
 INSERT INTO app.studio_execution_receipts(id,user_id,intent_id,kind,bucket,object_key,
   storage_version_id,sha256,byte_size,mime)
  VALUES(gen_random_uuid(),j.user_id,p_id,p_kind,p_bucket,p_key,p_version,p_hash,p_bytes,p_mime)
  ON CONFLICT(intent_id,kind,sha256) DO NOTHING;
END $$;

-- Only claim an output provably produced by this intent. A basis drift after
-- submission still writes the candidate (real bytes) but does NOT promote it
-- to the slot's current output, so a stale executor cannot override eligibility.
CREATE FUNCTION app.complete_studio_intent(p_id uuid,p_owner text,p_fence bigint,
 p_output uuid,p_version uuid,p_asset uuid,p_bucket text,p_key text,p_storage_version text,
 p_hash text,p_bytes bigint,p_mime text,p_provenance jsonb) RETURNS jsonb
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE j app.studio_execution_intents; p app.studio_projects; drift text; current_scope boolean;
BEGIN
 SELECT * INTO j FROM app.studio_execution_intents WHERE id=p_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'studio_intent_not_found'; END IF;
 PERFORM set_config('app.user_id',j.user_id::text,true);
 SELECT * INTO p FROM app.studio_projects WHERE id=j.project_id;
 PERFORM 1 FROM app.studio_skus WHERE id=p.sku_id FOR UPDATE;
 SELECT * INTO p FROM app.studio_projects WHERE id=j.project_id FOR UPDATE;
 SELECT * INTO j FROM app.studio_execution_intents WHERE id=p_id FOR UPDATE;
 IF p_fence IS NULL OR p_owner IS NULL OR j.lease_until IS NULL OR j.fencing_token<>p_fence
    OR j.lease_owner IS DISTINCT FROM p_owner OR j.lease_until<now()
    OR j.status NOT IN ('submitted','uncertain') THEN
  RAISE EXCEPTION 'stale_studio_lease' USING ERRCODE='55000'; END IF;
 IF j.snapshot='{}'::jsonb OR j.frozen_basis='{}'::jsonb THEN RAISE EXCEPTION 'snapshot_required'; END IF;
 IF p_provenance->>'execution_intent_id' IS DISTINCT FROM p_id::text
    OR p_provenance->>'prompt_id' IS DISTINCT FROM j.prompt_id::text
    OR p_provenance->>'workflow_sha256' IS DISTINCT FROM j.snapshot->>'workflow_sha256'
    OR p_provenance->>'output_node_id' IS DISTINCT FROM j.snapshot->>'output_node_id'
    OR p_provenance->>'host_output_sha256' IS NULL
    OR p_hash !~ '^[0-9a-f]{64}$' THEN
  RAISE EXCEPTION 'output_not_provably_bound_to_intent'; END IF;
 drift:=ops.studio_basis_drift(j,j.frozen_basis);
 current_scope:=drift IS NULL AND NOT j.cancel_requested
   AND EXISTS(SELECT 1 FROM app.studio_slots WHERE id=j.slot_id AND NOT archived);
 -- A completed stale candidate still describes the frozen spec, never the
 -- project's newer dimensions. The manual-import helper checks current spec
 -- and therefore cannot be used for this historical execution result.
 IF p_key IS DISTINCT FROM 'studio/'||j.user_id::text||'/'||j.project_id::text||'/'||p_version::text
    OR p_mime NOT IN ('image/png','image/jpeg') OR p_bytes<=0
    OR p_bytes>(j.frozen_basis->'output_spec'->>'max_bytes')::bigint THEN
  RAISE EXCEPTION 'invalid_studio_candidate'; END IF;
 INSERT INTO app.assets(id,user_id,product_id,kind,status)
  VALUES(p_asset,j.user_id,j.product_id,'final','uploading');
 INSERT INTO app.asset_versions(id,user_id,product_id,asset_id,version_number,bucket,object_key,
  storage_version_id,sha256,mime,width,height,byte_size,color_space,canonical,source_version_id)
  VALUES(p_version,j.user_id,j.product_id,p_asset,1,p_bucket,p_key,p_storage_version,p_hash,p_mime,
   (j.frozen_basis->'output_spec'->>'width')::integer,
   (j.frozen_basis->'output_spec'->>'height')::integer,p_bytes,'sRGB',p_mime='image/png',j.source_asset_version_id);
 UPDATE app.assets SET status='ready',current_version_id=p_version WHERE id=p_asset AND user_id=j.user_id;
 INSERT INTO app.studio_outputs(id,user_id,product_id,project_id,slot_id,plan_id,asset_version_id,
  source_asset_version_id,route,provenance,idempotency_key,request_hash,execution_intent_id)
  VALUES(p_output,j.user_id,j.product_id,j.project_id,j.slot_id,j.plan_id,p_version,
   j.source_asset_version_id,'comfyui',p_provenance,'comfy:'||p_id::text,j.request_hash,p_id);
 IF current_scope THEN UPDATE app.studio_slots SET current_output_id=p_output WHERE id=j.slot_id; END IF;
 UPDATE app.studio_projects SET revision=revision+1 WHERE id=j.project_id;
 UPDATE app.studio_execution_intents SET status='succeeded',
  result=jsonb_build_object('output_id',p_output,'review_state','pending','current_scope',current_scope,
   'basis_drift',drift,'real_model_execution',j.execution_kind='image_inference',
   'execution_kind',j.execution_kind),
  lease_owner=NULL,lease_until=NULL,updated_at=now() WHERE id=p_id;
 RETURN jsonb_build_object('output_id',p_output,'current_scope',current_scope,'basis_drift',drift);
END $$;

ALTER FUNCTION ops.studio_frozen_basis(app.studio_execution_intents) OWNER TO app_executor;
ALTER FUNCTION ops.studio_basis_drift(app.studio_execution_intents,jsonb) OWNER TO app_executor;
ALTER FUNCTION ops.claim_studio_intent(uuid,text) OWNER TO app_executor;
ALTER FUNCTION ops.advance_studio_intent(uuid,text,bigint,text,jsonb) OWNER TO app_executor;
ALTER FUNCTION ops.read_studio_intent_state(uuid,text,bigint) OWNER TO app_executor;
REVOKE ALL ON FUNCTION ops.read_studio_intent_state(uuid,text,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ops.read_studio_intent_state(uuid,text,bigint) TO app_worker;
ALTER FUNCTION app.cancel_studio_intent(uuid) OWNER TO app_executor;
ALTER FUNCTION ops.append_studio_receipt(uuid,text,text,text,text,text,bigint,text) OWNER TO app_executor;
ALTER FUNCTION app.complete_studio_intent(uuid,text,bigint,uuid,uuid,uuid,text,text,text,text,bigint,text,jsonb) OWNER TO app_executor;
REVOKE ALL ON FUNCTION ops.studio_frozen_basis(app.studio_execution_intents),
 ops.studio_basis_drift(app.studio_execution_intents,jsonb),
 ops.claim_studio_intent(uuid,text),ops.advance_studio_intent(uuid,text,bigint,text,jsonb),
 app.cancel_studio_intent(uuid),ops.append_studio_receipt(uuid,text,text,text,text,text,bigint,text),
 app.complete_studio_intent(uuid,text,bigint,uuid,uuid,uuid,text,text,text,text,bigint,text,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ops.claim_studio_intent(uuid,text),
 ops.advance_studio_intent(uuid,text,bigint,text,jsonb),
 ops.append_studio_receipt(uuid,text,text,text,text,text,bigint,text),
 app.complete_studio_intent(uuid,text,bigint,uuid,uuid,uuid,text,text,text,text,bigint,text,jsonb) TO app_worker;
GRANT EXECUTE ON FUNCTION app.cancel_studio_intent(uuid) TO app_api;
GRANT UPDATE(id) ON app.studio_skus TO app_executor;
