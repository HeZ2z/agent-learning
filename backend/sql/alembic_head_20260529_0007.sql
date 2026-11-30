BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 20260517_0001

CREATE TYPE learning_session_state AS ENUM ('IDLE', 'PROFILING', 'DIAGNOSING', 'PATH_PLANNING', 'RESOURCE_GENERATING', 'AWAITING_FEEDBACK', 'UPDATING_PROFILE');

CREATE TYPE learning_pack_status AS ENUM ('generating', 'ready', 'viewed', 'completed');

CREATE TYPE resource_type AS ENUM ('personalized_note', 'knowledge_card', 'practice_quiz', 'mistake_analysis', 'code_lab', 'extra');

CREATE TYPE task_kind AS ENUM ('learning_pack_generation', 'code_lab_submission');

CREATE TYPE task_status AS ENUM ('queued', 'running', 'completed', 'failed');

CREATE TYPE code_submission_status AS ENUM ('queued', 'running', 'completed', 'failed');

CREATE TABLE learning_sessions (
    student_id VARCHAR(128) NOT NULL, 
    state learning_session_state NOT NULL, 
    current_profile_id UUID, 
    current_learning_path_id UUID, 
    current_learning_pack_id UUID, 
    profiling_context JSONB NOT NULL, 
    diagnosis_context JSONB NOT NULL, 
    material_reflection_context JSONB NOT NULL, 
    orchestrator_context JSONB NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_learning_sessions PRIMARY KEY (id)
);

CREATE INDEX ix_learning_sessions_student_id ON learning_sessions (student_id);

CREATE TABLE async_tasks (
    learning_session_id UUID, 
    kind task_kind NOT NULL, 
    status task_status NOT NULL, 
    stage VARCHAR(128) NOT NULL, 
    message TEXT NOT NULL, 
    result JSONB, 
    error TEXT NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_async_tasks PRIMARY KEY (id), 
    CONSTRAINT ck_async_tasks_result_only_when_completed CHECK ((result IS NULL) OR (status = 'completed')), 
    CONSTRAINT fk_async_tasks_learning_session_id_learning_sessions FOREIGN KEY(learning_session_id) REFERENCES learning_sessions (id) ON DELETE CASCADE
);

CREATE INDEX ix_async_tasks_kind_status ON async_tasks (kind, status);

CREATE INDEX ix_async_tasks_learning_session_id ON async_tasks (learning_session_id);

CREATE TABLE student_profiles (
    student_id VARCHAR(128) NOT NULL, 
    learning_session_id UUID NOT NULL, 
    version INTEGER NOT NULL, 
    summary TEXT NOT NULL, 
    goals JSONB NOT NULL, 
    resource_preferences JSONB NOT NULL, 
    weak_modules JSONB NOT NULL, 
    stuck_point_types JSONB NOT NULL, 
    knowledge_point_mastery JSONB NOT NULL, 
    error_mode_stats JSONB NOT NULL, 
    code_ability JSONB NOT NULL, 
    path_planning_hints JSONB NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_student_profiles PRIMARY KEY (id), 
    CONSTRAINT fk_student_profiles_learning_session_id_learning_sessions FOREIGN KEY(learning_session_id) REFERENCES learning_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT uq_student_profiles_session_version UNIQUE (learning_session_id, version)
);

CREATE INDEX ix_student_profiles_learning_session_id ON student_profiles (learning_session_id);

CREATE INDEX ix_student_profiles_student_id ON student_profiles (student_id);

CREATE TABLE diagnostic_reports (
    learning_session_id UUID NOT NULL, 
    profile_id UUID, 
    selected_question_ids JSONB NOT NULL, 
    answers JSONB NOT NULL, 
    weak_module_signals JSONB NOT NULL, 
    stuck_point_signals JSONB NOT NULL, 
    error_mode_tags JSONB NOT NULL, 
    source_refs JSONB NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_diagnostic_reports PRIMARY KEY (id), 
    CONSTRAINT fk_diagnostic_reports_learning_session_id_learning_sessions FOREIGN KEY(learning_session_id) REFERENCES learning_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT fk_diagnostic_reports_profile_id_student_profiles FOREIGN KEY(profile_id) REFERENCES student_profiles (id) ON DELETE SET NULL
);

CREATE INDEX ix_diagnostic_reports_learning_session_id ON diagnostic_reports (learning_session_id);

CREATE INDEX ix_diagnostic_reports_profile_id ON diagnostic_reports (profile_id);

CREATE TABLE learning_paths (
    learning_session_id UUID NOT NULL, 
    profile_id UUID, 
    version INTEGER NOT NULL, 
    rationale TEXT NOT NULL, 
    planning_context JSONB NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_learning_paths PRIMARY KEY (id), 
    CONSTRAINT fk_learning_paths_learning_session_id_learning_sessions FOREIGN KEY(learning_session_id) REFERENCES learning_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT fk_learning_paths_profile_id_student_profiles FOREIGN KEY(profile_id) REFERENCES student_profiles (id) ON DELETE SET NULL, 
    CONSTRAINT uq_learning_paths_session_version UNIQUE (learning_session_id, version)
);

CREATE INDEX ix_learning_paths_learning_session_id ON learning_paths (learning_session_id);

CREATE INDEX ix_learning_paths_profile_id ON learning_paths (profile_id);

CREATE TABLE learning_path_nodes (
    learning_path_id UUID NOT NULL, 
    position INTEGER NOT NULL, 
    node_type VARCHAR(64) NOT NULL, 
    module VARCHAR(128) NOT NULL, 
    title VARCHAR(255) NOT NULL, 
    status VARCHAR(64) NOT NULL, 
    knowledge_node_refs JSONB NOT NULL, 
    rationale TEXT NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_learning_path_nodes PRIMARY KEY (id), 
    CONSTRAINT fk_learning_path_nodes_learning_path_id_learning_paths FOREIGN KEY(learning_path_id) REFERENCES learning_paths (id) ON DELETE CASCADE, 
    CONSTRAINT uq_learning_path_nodes_path_position UNIQUE (learning_path_id, position)
);

CREATE INDEX ix_learning_path_nodes_learning_path_id ON learning_path_nodes (learning_path_id);

CREATE TABLE learning_packs (
    learning_session_id UUID NOT NULL, 
    learning_path_node_id UUID NOT NULL, 
    version INTEGER NOT NULL, 
    status learning_pack_status NOT NULL, 
    generation_context JSONB NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_learning_packs PRIMARY KEY (id), 
    CONSTRAINT fk_learning_packs_learning_path_node_id_learning_path_nodes FOREIGN KEY(learning_path_node_id) REFERENCES learning_path_nodes (id) ON DELETE CASCADE, 
    CONSTRAINT fk_learning_packs_learning_session_id_learning_sessions FOREIGN KEY(learning_session_id) REFERENCES learning_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT uq_learning_packs_node_version UNIQUE (learning_path_node_id, version)
);

CREATE INDEX ix_learning_packs_learning_path_node_id ON learning_packs (learning_path_node_id);

CREATE INDEX ix_learning_packs_learning_session_id ON learning_packs (learning_session_id);

CREATE TABLE node_feedback (
    learning_session_id UUID NOT NULL, 
    learning_path_node_id UUID NOT NULL, 
    practice_performance JSONB NOT NULL, 
    self_assessed_mastery VARCHAR(64), 
    help_request VARCHAR(255), 
    resource_completion JSONB NOT NULL, 
    time_spent_seconds INTEGER, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_node_feedback PRIMARY KEY (id), 
    CONSTRAINT fk_node_feedback_learning_path_node_id_learning_path_nodes FOREIGN KEY(learning_path_node_id) REFERENCES learning_path_nodes (id) ON DELETE CASCADE, 
    CONSTRAINT fk_node_feedback_learning_session_id_learning_sessions FOREIGN KEY(learning_session_id) REFERENCES learning_sessions (id) ON DELETE CASCADE
);

CREATE INDEX ix_node_feedback_learning_path_node_id ON node_feedback (learning_path_node_id);

CREATE INDEX ix_node_feedback_learning_session_id ON node_feedback (learning_session_id);

CREATE TABLE resource_items (
    learning_pack_id UUID NOT NULL, 
    position INTEGER NOT NULL, 
    type resource_type NOT NULL, 
    title VARCHAR(255) NOT NULL, 
    content JSONB NOT NULL, 
    source_refs JSONB NOT NULL, 
    personalization_reason TEXT NOT NULL, 
    completion_status VARCHAR(64) NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_resource_items PRIMARY KEY (id), 
    CONSTRAINT fk_resource_items_learning_pack_id_learning_packs FOREIGN KEY(learning_pack_id) REFERENCES learning_packs (id) ON DELETE CASCADE, 
    CONSTRAINT uq_resource_items_pack_position UNIQUE (learning_pack_id, position)
);

CREATE INDEX ix_resource_items_learning_pack_id ON resource_items (learning_pack_id);

CREATE TABLE code_lab_submissions (
    learning_session_id UUID NOT NULL, 
    resource_item_id UUID, 
    async_task_id UUID, 
    status code_submission_status NOT NULL, 
    language VARCHAR(64) NOT NULL, 
    raw_code TEXT NOT NULL, 
    passed BOOLEAN, 
    failed_cases JSONB NOT NULL, 
    error_mode_tags JSONB NOT NULL, 
    source_refs JSONB NOT NULL, 
    judge_output JSONB NOT NULL, 
    judge_error TEXT NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_code_lab_submissions PRIMARY KEY (id), 
    CONSTRAINT fk_code_lab_submissions_async_task_id_async_tasks FOREIGN KEY(async_task_id) REFERENCES async_tasks (id) ON DELETE SET NULL, 
    CONSTRAINT fk_code_lab_submissions_learning_session_id_learning_sessions FOREIGN KEY(learning_session_id) REFERENCES learning_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT fk_code_lab_submissions_resource_item_id_resource_items FOREIGN KEY(resource_item_id) REFERENCES resource_items (id) ON DELETE SET NULL
);

CREATE INDEX ix_code_lab_submissions_async_task_id ON code_lab_submissions (async_task_id);

CREATE INDEX ix_code_lab_submissions_learning_session_id ON code_lab_submissions (learning_session_id);

CREATE INDEX ix_code_lab_submissions_resource_item_id ON code_lab_submissions (resource_item_id);

CREATE TABLE resource_feedback (
    learning_session_id UUID NOT NULL, 
    resource_item_id UUID NOT NULL, 
    usefulness VARCHAR(64), 
    perceived_difficulty VARCHAR(64), 
    quality_issues JSONB NOT NULL, 
    comment TEXT NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_resource_feedback PRIMARY KEY (id), 
    CONSTRAINT fk_resource_feedback_learning_session_id_learning_sessions FOREIGN KEY(learning_session_id) REFERENCES learning_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT fk_resource_feedback_resource_item_id_resource_items FOREIGN KEY(resource_item_id) REFERENCES resource_items (id) ON DELETE CASCADE
);

CREATE INDEX ix_resource_feedback_learning_session_id ON resource_feedback (learning_session_id);

CREATE INDEX ix_resource_feedback_resource_item_id ON resource_feedback (resource_item_id);

INSERT INTO alembic_version (version_num) VALUES ('20260517_0001') RETURNING alembic_version.version_num;

-- Running upgrade 20260517_0001 -> 20260522_0002

ALTER TABLE student_profiles ADD COLUMN style_hint_stats JSONB DEFAULT '{"ITERATIVE_NOT_EXPECTED": 0}'::jsonb NOT NULL;

ALTER TABLE code_lab_submissions ADD COLUMN style_hints JSONB DEFAULT '[]'::jsonb NOT NULL;

UPDATE student_profiles
        SET style_hint_stats = jsonb_set(
                style_hint_stats,
                '{ITERATIVE_NOT_EXPECTED}',
                COALESCE(error_mode_stats->'ITERATIVE_NOT_EXPECTED', '0'::jsonb),
                true
                               ),
            error_mode_stats = error_mode_stats - 'ITERATIVE_NOT_EXPECTED'
        WHERE error_mode_stats ? 'ITERATIVE_NOT_EXPECTED';

ALTER TABLE student_profiles ALTER COLUMN style_hint_stats DROP DEFAULT;

ALTER TABLE code_lab_submissions ALTER COLUMN style_hints DROP DEFAULT;

UPDATE alembic_version SET version_num='20260522_0002' WHERE alembic_version.version_num = '20260517_0001';

-- Running upgrade 20260522_0002 -> 20260525_0003

CREATE TYPE code_submission_input_mode AS ENUM ('function_definition', 'function_body', 'unknown');

CREATE TYPE code_submission_attempt_status AS ENUM ('accepted', 'rejected');

CREATE TYPE code_submission_rejection_code AS ENUM ('invalid_syntax', 'wrong_function_name', 'wrong_parameter_list', 'unsupported_top_level_construct', 'disallowed_import', 'disallowed_call', 'disallowed_name', 'normalization_failed', 'static_validation_failed');

CREATE TABLE code_lab_submission_attempts (
    learning_session_id UUID NOT NULL, 
    resource_item_id UUID NOT NULL, 
    raw_code TEXT NOT NULL, 
    input_mode code_submission_input_mode NOT NULL, 
    normalizer_version VARCHAR(64) NOT NULL, 
    status code_submission_attempt_status NOT NULL, 
    rejection_code code_submission_rejection_code, 
    violations JSONB DEFAULT '[]'::jsonb NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_code_lab_submission_attempts PRIMARY KEY (id), 
    CONSTRAINT fk_code_lab_submission_attempts_learning_session_id_lea_9f42 FOREIGN KEY(learning_session_id) REFERENCES learning_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT fk_code_lab_submission_attempts_resource_item_id_resource_items FOREIGN KEY(resource_item_id) REFERENCES resource_items (id) ON DELETE CASCADE
);

CREATE INDEX ix_code_lab_submission_attempts_learning_session_id ON code_lab_submission_attempts (learning_session_id);

CREATE INDEX ix_code_lab_submission_attempts_resource_item_id ON code_lab_submission_attempts (resource_item_id);

CREATE INDEX ix_code_lab_submission_attempts_session_created ON code_lab_submission_attempts (learning_session_id, created_at);

ALTER TABLE code_lab_submissions ADD COLUMN attempt_id UUID;

ALTER TABLE code_lab_submissions ADD COLUMN normalized_code TEXT;

ALTER TABLE code_lab_submissions ADD COLUMN input_mode code_submission_input_mode;

ALTER TABLE code_lab_submissions ADD COLUMN normalizer_version VARCHAR(64);

DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM code_lab_submissions WHERE resource_item_id IS NULL
            ) THEN
                RAISE EXCEPTION
                    'Cannot migrate code_lab_submissions with NULL resource_item_id; clean orphan submissions before applying 20260525_0003.';
            END IF;
        END $$;

CREATE
        TEMPORARY TABLE code_lab_submission_attempt_backfill (
            submission_id UUID PRIMARY KEY,
            attempt_id UUID NOT NULL
        ) ON COMMIT DROP;

INSERT INTO code_lab_submission_attempt_backfill (submission_id, attempt_id)
        SELECT id, gen_random_uuid()
        FROM code_lab_submissions;

INSERT INTO code_lab_submission_attempts (id,
                                                  learning_session_id,
                                                  resource_item_id,
                                                  raw_code,
                                                  input_mode,
                                                  normalizer_version,
                                                  status,
                                                  violations,
                                                  created_at,
                                                  updated_at)
        SELECT backfill.attempt_id,
               submissions.learning_session_id,
               submissions.resource_item_id,
               submissions.raw_code,
               'unknown',
               'legacy_unversioned',
               'accepted',
               '[]'::jsonb, submissions.created_at,
               submissions.updated_at
        FROM code_lab_submissions AS submissions
                 JOIN code_lab_submission_attempt_backfill AS backfill
                      ON backfill.submission_id = submissions.id;

UPDATE code_lab_submissions AS submissions
        SET attempt_id         = backfill.attempt_id,
            normalized_code    = submissions.raw_code,
            input_mode         = 'unknown',
            normalizer_version = 'legacy_unversioned' FROM code_lab_submission_attempt_backfill AS backfill
        WHERE backfill.submission_id = submissions.id;

ALTER TABLE code_lab_submissions ALTER COLUMN attempt_id SET NOT NULL;

ALTER TABLE code_lab_submissions ALTER COLUMN normalized_code SET NOT NULL;

ALTER TABLE code_lab_submissions ALTER COLUMN input_mode SET NOT NULL;

ALTER TABLE code_lab_submissions ALTER COLUMN normalizer_version SET NOT NULL;

CREATE INDEX ix_code_lab_submissions_attempt_id ON code_lab_submissions (attempt_id);

ALTER TABLE code_lab_submissions ADD CONSTRAINT uq_code_lab_submissions_attempt_id UNIQUE (attempt_id);

ALTER TABLE code_lab_submissions ADD CONSTRAINT fk_code_lab_submissions_attempt_id_code_lab_submission_attempts FOREIGN KEY(attempt_id) REFERENCES code_lab_submission_attempts (id) ON DELETE RESTRICT;

ALTER TABLE code_lab_submission_attempts ALTER COLUMN violations DROP DEFAULT;

UPDATE alembic_version SET version_num='20260525_0003' WHERE alembic_version.version_num = '20260522_0002';

-- Running upgrade 20260525_0003 -> 20260526_0004

CREATE UNIQUE INDEX uq_resource_items_pack_mistake_analysis ON resource_items (learning_pack_id) WHERE type = 'mistake_analysis';

UPDATE alembic_version SET version_num='20260526_0004' WHERE alembic_version.version_num = '20260525_0003';

-- Running upgrade 20260526_0004 -> 20260527_0005

CREATE TABLE profiling_submissions (
    id UUID NOT NULL, 
    learning_session_id UUID NOT NULL, 
    student_id VARCHAR(128) NOT NULL, 
    evidence JSONB DEFAULT '{}'::jsonb NOT NULL, 
    derived_profile_id UUID, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_profiling_submissions PRIMARY KEY (id), 
    CONSTRAINT fk_profiling_submissions_session FOREIGN KEY(learning_session_id) REFERENCES learning_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT fk_profiling_submissions_profile FOREIGN KEY(derived_profile_id) REFERENCES student_profiles (id) ON DELETE SET NULL, 
    CONSTRAINT uq_profiling_submissions_session UNIQUE (learning_session_id)
);

CREATE INDEX ix_profiling_submissions_learning_session_id ON profiling_submissions (learning_session_id);

CREATE INDEX ix_profiling_submissions_student_id ON profiling_submissions (student_id);

ALTER TABLE student_profiles ADD COLUMN evidence_refs JSONB DEFAULT '[]'::jsonb NOT NULL;

UPDATE alembic_version SET version_num='20260527_0005' WHERE alembic_version.version_num = '20260526_0004';

-- Running upgrade 20260527_0005 -> 20260528_0006

ALTER TABLE student_profiles ADD COLUMN analysis_provider VARCHAR(32);

UPDATE student_profiles SET analysis_provider = 'rule_based' WHERE analysis_provider IS NULL;

ALTER TABLE student_profiles ALTER COLUMN analysis_provider SET NOT NULL;

ALTER TABLE student_profiles ADD CONSTRAINT ck_student_profiles_ck_analysis_provider CHECK (analysis_provider IN ('rule_based', 'llm', 'llm_fallback_rule_based'));

UPDATE alembic_version SET version_num='20260528_0006' WHERE alembic_version.version_num = '20260527_0005';

-- Running upgrade 20260528_0006 -> 20260529_0007

ALTER TABLE learning_packs ADD COLUMN generation_source VARCHAR(32);

ALTER TABLE learning_packs ADD COLUMN fallback_reason VARCHAR(64);

UPDATE learning_packs SET generation_source = 'static' WHERE generation_source IS NULL;

ALTER TABLE learning_packs ALTER COLUMN generation_source SET NOT NULL;

ALTER TABLE learning_packs ADD CONSTRAINT ck_learning_packs_ck_learning_packs_generation_source CHECK (generation_source IN ('static', 'llm'));

ALTER TABLE learning_packs ADD CONSTRAINT ck_learning_packs_ck_learning_packs_fallback_reason CHECK (fallback_reason IS NULL OR fallback_reason IN ('llm_generation_failed', 'llm_output_invalid'));

UPDATE alembic_version SET version_num='20260529_0007' WHERE alembic_version.version_num = '20260528_0006';

COMMIT;

