-- A library made by Dictum 5.0.10 (schema 9): a meeting with notes and a recap, requirements, a material, a whisper.
-- tests/test_upgrade.py opens it with the current version.
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE projects (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, local_only INTEGER NOT NULL DEFAULT 0,
  archived INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, created_by TEXT NOT NULL, updated_at REAL NOT NULL, updated_by TEXT NOT NULL, language TEXT NOT NULL DEFAULT 'auto', jira_quotes TEXT NOT NULL DEFAULT 'auto', auto_extract INTEGER NOT NULL DEFAULT 1, analysis INTEGER NOT NULL DEFAULT 1, asr_lang TEXT NOT NULL DEFAULT 'ru');
CREATE TABLE sources (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
  kind TEXT NOT NULL, title TEXT NOT NULL, original_filename TEXT,
  status TEXT NOT NULL, error TEXT, duration REAL, speakers INTEGER, asr_model TEXT,
  diarized INTEGER NOT NULL DEFAULT 0, import_format TEXT, audio_file TEXT, text TEXT, words_json TEXT,
  meta_json TEXT, deleted_at REAL, notes TEXT, recap_style TEXT,
  created_at REAL NOT NULL, created_by TEXT NOT NULL, updated_at REAL NOT NULL, updated_by TEXT NOT NULL);
CREATE INDEX sources_by_project ON sources(project_id, deleted_at, created_at);
CREATE TABLE segments (
  source_id TEXT NOT NULL REFERENCES sources(id), idx INTEGER NOT NULL,
  speaker TEXT, start REAL, "end" REAL, text TEXT NOT NULL, original_text TEXT, provisional INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (source_id, idx));
CREATE TABLE speakers (
  source_id TEXT NOT NULL REFERENCES sources(id), label TEXT NOT NULL, name TEXT NOT NULL,
  updated_at REAL NOT NULL, updated_by TEXT NOT NULL, PRIMARY KEY (source_id, label));
CREATE TABLE summaries (
  id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id),
  provider TEXT NOT NULL, model TEXT NOT NULL, text TEXT NOT NULL,
  created_at REAL NOT NULL, created_by TEXT NOT NULL, style TEXT NOT NULL DEFAULT 'brief', through_idx INTEGER);
CREATE INDEX summaries_by_source ON summaries(source_id, created_at);
CREATE TABLE audit_log (
  id TEXT PRIMARY KEY, entity TEXT NOT NULL, entity_id TEXT NOT NULL, action TEXT NOT NULL,
  before_json TEXT, after_json TEXT, at REAL NOT NULL, by TEXT NOT NULL);
CREATE INDEX audit_by_entity ON audit_log(entity, entity_id, at);
CREATE TABLE atoms (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
  type TEXT NOT NULL, statement TEXT NOT NULL, original_statement TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending', merged_into TEXT, model TEXT,
  created_at REAL NOT NULL, created_by TEXT NOT NULL, updated_at REAL NOT NULL, updated_by TEXT NOT NULL, deleted_at REAL, reject_reason TEXT, priority TEXT, q_state TEXT, answer TEXT, answer_source TEXT, origin TEXT, live INTEGER NOT NULL DEFAULT 0, stale_evidence INTEGER NOT NULL DEFAULT 0);
CREATE INDEX atoms_by_project ON atoms(project_id, status, created_at);
CREATE TABLE evidence (
  id TEXT PRIMARY KEY, atom_id TEXT NOT NULL REFERENCES atoms(id), source_id TEXT NOT NULL REFERENCES sources(id),
  segment_idx INTEGER, start REAL, speaker TEXT, quote TEXT NOT NULL, created_at REAL NOT NULL);
CREATE INDEX evidence_by_atom ON evidence(atom_id);
CREATE INDEX evidence_by_source ON evidence(source_id);
CREATE TABLE conflicts (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
  atom_a TEXT NOT NULL REFERENCES atoms(id), atom_b TEXT NOT NULL REFERENCES atoms(id),
  description TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', resolution TEXT, question_atom TEXT,
  created_at REAL NOT NULL, created_by TEXT NOT NULL, resolved_at REAL, resolved_by TEXT);
CREATE INDEX conflicts_by_project ON conflicts(project_id, status);
CREATE TABLE documents (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), title TEXT NOT NULL,
  template TEXT NOT NULL DEFAULT 'neutral',
  created_at REAL NOT NULL, created_by TEXT NOT NULL, updated_at REAL NOT NULL, updated_by TEXT NOT NULL, kind TEXT, deleted_at REAL, decompose INTEGER);
CREATE TABLE doc_versions (
  id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id), number INTEGER NOT NULL,
  content_json TEXT NOT NULL, snapshot_json TEXT NOT NULL, atom_count INTEGER NOT NULL,
  provider TEXT, model TEXT, mode TEXT, created_at REAL NOT NULL, created_by TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft', status_at REAL, status_by TEXT,
  UNIQUE(document_id, number));
CREATE TABLE requirement_ids (
  project_id TEXT NOT NULL REFERENCES projects(id), prefix TEXT NOT NULL, number INTEGER NOT NULL,
  atom_id TEXT NOT NULL REFERENCES atoms(id), created_at REAL NOT NULL,
  PRIMARY KEY (project_id, prefix, number), UNIQUE (atom_id, prefix));
CREATE TABLE free_blocks (
  id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id), section TEXT NOT NULL,
  text TEXT NOT NULL, position REAL NOT NULL, deleted_at REAL,
  created_at REAL NOT NULL, created_by TEXT NOT NULL, updated_at REAL NOT NULL, updated_by TEXT NOT NULL);
CREATE TABLE backlog_items (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), parent_id TEXT,
  kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', goal TEXT NOT NULL DEFAULT '',
  acceptance_json TEXT NOT NULL DEFAULT '[]', refs_json TEXT NOT NULL DEFAULT '[]', invest_json TEXT NOT NULL DEFAULT '[]',
  included INTEGER NOT NULL DEFAULT 1, generated INTEGER NOT NULL DEFAULT 0, pinned INTEGER NOT NULL DEFAULT 0,
  position REAL NOT NULL, frd_version INTEGER, jira_key TEXT, deleted_at REAL,
  created_at REAL NOT NULL, created_by TEXT NOT NULL, updated_at REAL NOT NULL, updated_by TEXT NOT NULL, jira_hash TEXT, jira_pushed_at REAL, jira_remote_updated TEXT, jira_url TEXT, priority TEXT);
CREATE INDEX backlog_by_project ON backlog_items(project_id, deleted_at, position);
CREATE TABLE action_items (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), source_id TEXT REFERENCES sources(id),
  text TEXT NOT NULL, owner TEXT, due TEXT, status TEXT NOT NULL DEFAULT 'open', quote TEXT, segment_idx INTEGER,
  start REAL, deleted_at REAL,
  created_at REAL NOT NULL, created_by TEXT NOT NULL, updated_at REAL NOT NULL, updated_by TEXT NOT NULL);
CREATE INDEX actions_by_project ON action_items(project_id, deleted_at, created_at);
CREATE TABLE jira_targets (
  project_id TEXT PRIMARY KEY REFERENCES projects(id), cloud_id TEXT NOT NULL, site_url TEXT NOT NULL,
  project_key TEXT NOT NULL, project_name TEXT, types_json TEXT NOT NULL DEFAULT '{}',
  updated_at REAL NOT NULL, updated_by TEXT NOT NULL);
CREATE TABLE project_skills (
  project_id TEXT NOT NULL REFERENCES projects(id), stage TEXT NOT NULL, skill TEXT NOT NULL,
  updated_at REAL NOT NULL, updated_by TEXT NOT NULL, PRIMARY KEY (project_id, stage));
CREATE TABLE quality_dismissals (
  document_id TEXT NOT NULL REFERENCES documents(id), atom_id TEXT NOT NULL, rule TEXT NOT NULL,
  statement TEXT NOT NULL, created_at REAL NOT NULL, created_by TEXT NOT NULL,
  PRIMARY KEY (document_id, atom_id, rule));
CREATE TABLE materials (
  source_id TEXT PRIMARY KEY REFERENCES sources(id), material_kind TEXT NOT NULL,
  path TEXT, url TEXT, size INTEGER, in_context INTEGER NOT NULL DEFAULT 1, synced_at REAL, error TEXT);
CREATE TABLE labels (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL, color TEXT NOT NULL,
  centroid BLOB, created_at REAL NOT NULL, deleted_at REAL, UNIQUE(project_id, name));
CREATE TABLE material_labels (
  source_id TEXT NOT NULL REFERENCES sources(id), label_id TEXT NOT NULL REFERENCES labels(id),
  assigned_by TEXT NOT NULL, score REAL, PRIMARY KEY (source_id, label_id));
CREATE TABLE material_chunks (
  id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id), idx INTEGER NOT NULL, text TEXT NOT NULL,
  embedding BLOB);
CREATE INDEX chunks_by_source ON material_chunks(source_id, idx);
CREATE TABLE source_embeddings (
  entity TEXT NOT NULL, entity_id TEXT NOT NULL, idx INTEGER NOT NULL, text TEXT NOT NULL, embedding BLOB,
  PRIMARY KEY (entity, entity_id, idx));
CREATE TABLE ask_history (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL,
  citations_json TEXT NOT NULL, context_only INTEGER NOT NULL, created_at REAL NOT NULL);
CREATE INDEX ask_by_project ON ask_history(project_id, created_at);
CREATE TABLE whispers (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL, title TEXT NOT NULL, transcript TEXT NOT NULL,
  audio_file TEXT, due_at REAL, done_at REAL, project_id TEXT, notified_at REAL, deleted_at REAL,
  created_at REAL NOT NULL, updated_at REAL NOT NULL, atom_id TEXT);
CREATE INDEX whispers_by_time ON whispers(created_at);
CREATE TABLE usage (
  id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL,
  tokens_in INTEGER, tokens_out INTEGER, seconds REAL, project_id TEXT);
CREATE INDEX usage_by_time ON usage(at);
INSERT INTO meta VALUES ('schema_version', '9');
INSERT INTO projects VALUES ('6d2fcfb3-ea78-4a9d-806b-4e1129fa3497', 'Мой проект', 0, 0, 1760000002.0, 'ba', 1760000002.0, 'ba', 'auto', 'auto', 1, 1, 'ru');
INSERT INTO projects VALUES ('ed2a08c3-c09b-416d-986a-14e5366a1bbb', 'Секретный', 1, 0, 1760000023.0, 'ba', 1760000025.0, 'ba', 'auto', 'auto', 1, 1, 'ru');
INSERT INTO sources VALUES ('47298153-aa4c-4f86-bc43-5a068b52225d', '6d2fcfb3-ea78-4a9d-806b-4e1129fa3497', 'transcript', 'Звонок с дилером', NULL, 'ready', NULL, 6.0, 2, NULL, 0, NULL, NULL, 'x', NULL, NULL, NULL, '- уточнить про склад', NULL, 1760000004.0, 'ba', 1760000010.0, 'ba');
INSERT INTO sources VALUES ('393412a3-1eca-4a0a-8abc-de2759a2aaf8', '6d2fcfb3-ea78-4a9d-806b-4e1129fa3497', 'material', 'Регламент', NULL, 'ready', NULL, NULL, NULL, NULL, 0, 'md', NULL, 'Регламент: заявки дилеров', NULL, NULL, NULL, NULL, NULL, 1760000018.0, 'ba', 1760000020.0, 'ba');
INSERT INTO segments VALUES ('47298153-aa4c-4f86-bc43-5a068b52225d', 0, 'BA', 0.0, 2.0, 'Расскажите про заявки', NULL, 0);
INSERT INTO segments VALUES ('47298153-aa4c-4f86-bc43-5a068b52225d', 1, 'SPEAKER_00', 2.0, 6.0, 'Заявок приходит сорок в день', NULL, 0);
INSERT INTO segments VALUES ('393412a3-1eca-4a0a-8abc-de2759a2aaf8', 0, NULL, NULL, NULL, 'Регламент: заявки дилеров', NULL, 0);
INSERT INTO speakers VALUES ('47298153-aa4c-4f86-bc43-5a068b52225d', 'SPEAKER_00', 'Ирина', 1760000008.0, 'ba');
INSERT INTO summaries VALUES ('1c330e3c-5b6d-49e6-ba32-882dd7aa6ec4', '47298153-aa4c-4f86-bc43-5a068b52225d', 'claude', 'claude-opus-5', '## Главное
- сорок заявок в день', 1760000012.0, 'ba', 'brief', 1);
INSERT INTO audit_log VALUES ('d16d07ea-e694-4672-be79-f3bbc03a28da', 'project', '6d2fcfb3-ea78-4a9d-806b-4e1129fa3497', 'create', NULL, '{"id": "6d2fcfb3-ea78-4a9d-806b-4e1129fa3497", "name": "Мой проект", "local_only": false, "archived": false, "language": "auto", "jira_quotes": "auto", "auto_extract": true, "analysis": true, "asr_lang": "ru", "created_at": 1760000002.0, "created_by": "ba", "updated_at": 1760000002.0, "updated_by": "ba"}', 1760000003.0, 'ba');
INSERT INTO audit_log VALUES ('340dc21e-8af1-4d8f-9280-adabe5492e9d', 'source', '47298153-aa4c-4f86-bc43-5a068b52225d', 'create', NULL, '{"id": "47298153-aa4c-4f86-bc43-5a068b52225d", "project_id": "6d2fcfb3-ea78-4a9d-806b-4e1129fa3497", "kind": "transcript", "title": "Звонок с дилером", "original_filename": null, "status": "processing", "error": null, "duration": null, "speakers": null, "asr_model": null, "diarized": false, "import_format": null, "audio_file": null, "deleted_at": null, "created_at": 1760000004.0, "created_by": "ba", "updated_at": 1760000004.0, "updated_by": "ba", "meta": null}', 1760000005.0, 'ba');
INSERT INTO audit_log VALUES ('91dc1f01-b423-4006-bde1-eabe8df68a15', 'source', '47298153-aa4c-4f86-bc43-5a068b52225d', 'update', '{"id": "47298153-aa4c-4f86-bc43-5a068b52225d", "project_id": "6d2fcfb3-ea78-4a9d-806b-4e1129fa3497", "kind": "transcript", "title": "Звонок с дилером", "original_filename": null, "status": "processing", "error": null, "duration": null, "speakers": null, "asr_model": null, "diarized": false, "import_format": null, "audio_file": null, "deleted_at": null, "created_at": 1760000004.0, "created_by": "ba", "updated_at": 1760000004.0, "updated_by": "ba", "meta": null}', '{"id": "47298153-aa4c-4f86-bc43-5a068b52225d", "project_id": "6d2fcfb3-ea78-4a9d-806b-4e1129fa3497", "kind": "transcript", "title": "Звонок с дилером", "original_filename": null, "status": "ready", "error": null, "duration": 6.0, "speakers": 2, "asr_model": null, "diarized": false, "import_format": null, "audio_file": null, "deleted_at": null, "created_at": 1760000004.0, "created_by": "ba", "updated_at": 1760000006.0, "updated_by": "ba", "meta": null}', 1760000007.0, 'ba');
INSERT INTO audit_log VALUES ('671ffd36-7417-48da-a34b-5244e1d1dc7a', 'speaker', '47298153-aa4c-4f86-bc43-5a068b52225d:SPEAKER_00', 'rename', '{"name": "SPEAKER_00"}', '{"name": "Ирина"}', 1760000009.0, 'ba');
INSERT INTO audit_log VALUES ('2fb88ac2-cf51-4f34-ab89-9e0d909c542b', 'source', '47298153-aa4c-4f86-bc43-5a068b52225d', 'notes', '{"notes": ""}', '{"notes": "- уточнить про склад"}', 1760000011.0, 'ba');
INSERT INTO audit_log VALUES ('47b2e5b1-3e45-4e81-a02b-0436637d508e', 'summary', '1c330e3c-5b6d-49e6-ba32-882dd7aa6ec4', 'create', NULL, '{"source_id": "47298153-aa4c-4f86-bc43-5a068b52225d", "provider": "claude", "model": "claude-opus-5", "style": "brief", "through_idx": 1, "replaces": []}', 1760000013.0, 'ba');
INSERT INTO audit_log VALUES ('85fe9dbd-49bd-427e-a909-4e47ffd50fbc', 'atom', '7acbff24-a8a6-4fa0-8cb0-75636f544c64', 'create', NULL, '{"type": "functional", "statement": "Система считает заявки"}', 1760000015.0, 'ba');
INSERT INTO audit_log VALUES ('4f3d3090-72f9-450b-96f3-f6a185c471aa', 'atom', '616a0236-9f0a-44aa-940f-e94a3763ff35', 'create', NULL, '{"type": "question", "statement": "Кто отвечает за склад?"}', 1760000017.0, 'ba');
INSERT INTO audit_log VALUES ('37cae3e7-0c42-48e2-a8ce-70715d4194b7', 'source', '393412a3-1eca-4a0a-8abc-de2759a2aaf8', 'create', NULL, '{"id": "393412a3-1eca-4a0a-8abc-de2759a2aaf8", "project_id": "6d2fcfb3-ea78-4a9d-806b-4e1129fa3497", "kind": "material", "title": "Регламент", "original_filename": null, "status": "processing", "error": null, "duration": null, "speakers": null, "asr_model": null, "diarized": false, "import_format": "md", "audio_file": null, "deleted_at": null, "created_at": 1760000018.0, "created_by": "ba", "updated_at": 1760000018.0, "updated_by": "ba", "meta": null}', 1760000019.0, 'ba');
INSERT INTO audit_log VALUES ('aa467c10-7dd7-4794-bbbf-466418f6a1c6', 'source', '393412a3-1eca-4a0a-8abc-de2759a2aaf8', 'update', '{"id": "393412a3-1eca-4a0a-8abc-de2759a2aaf8", "project_id": "6d2fcfb3-ea78-4a9d-806b-4e1129fa3497", "kind": "material", "title": "Регламент", "original_filename": null, "status": "processing", "error": null, "duration": null, "speakers": null, "asr_model": null, "diarized": false, "import_format": "md", "audio_file": null, "deleted_at": null, "created_at": 1760000018.0, "created_by": "ba", "updated_at": 1760000018.0, "updated_by": "ba", "meta": null}', '{"id": "393412a3-1eca-4a0a-8abc-de2759a2aaf8", "project_id": "6d2fcfb3-ea78-4a9d-806b-4e1129fa3497", "kind": "material", "title": "Регламент", "original_filename": null, "status": "ready", "error": null, "duration": null, "speakers": null, "asr_model": null, "diarized": false, "import_format": "md", "audio_file": null, "deleted_at": null, "created_at": 1760000018.0, "created_by": "ba", "updated_at": 1760000020.0, "updated_by": "ba", "meta": null}', 1760000021.0, 'ba');
INSERT INTO audit_log VALUES ('a93ad1a4-5652-4d5c-acb6-83769c2a4420', 'project', 'ed2a08c3-c09b-416d-986a-14e5366a1bbb', 'create', NULL, '{"id": "ed2a08c3-c09b-416d-986a-14e5366a1bbb", "name": "Секретный", "local_only": false, "archived": false, "language": "auto", "jira_quotes": "auto", "auto_extract": true, "analysis": true, "asr_lang": "ru", "created_at": 1760000023.0, "created_by": "ba", "updated_at": 1760000023.0, "updated_by": "ba"}', 1760000024.0, 'ba');
INSERT INTO audit_log VALUES ('4082b9a4-27be-4370-a28f-a66a9efe7cd9', 'project', 'ed2a08c3-c09b-416d-986a-14e5366a1bbb', 'update', '{"id": "ed2a08c3-c09b-416d-986a-14e5366a1bbb", "name": "Секретный", "local_only": false, "archived": false, "language": "auto", "jira_quotes": "auto", "auto_extract": true, "analysis": true, "asr_lang": "ru", "created_at": 1760000023.0, "created_by": "ba", "updated_at": 1760000023.0, "updated_by": "ba"}', '{"id": "ed2a08c3-c09b-416d-986a-14e5366a1bbb", "name": "Секретный", "local_only": true, "archived": false, "language": "auto", "jira_quotes": "auto", "auto_extract": true, "analysis": true, "asr_lang": "ru", "created_at": 1760000023.0, "created_by": "ba", "updated_at": 1760000025.0, "updated_by": "ba"}', 1760000026.0, 'ba');
INSERT INTO atoms VALUES ('7acbff24-a8a6-4fa0-8cb0-75636f544c64', '6d2fcfb3-ea78-4a9d-806b-4e1129fa3497', 'functional', 'Система считает заявки', 'Система считает заявки', 'pending', NULL, NULL, 1760000014.0, 'ba', 1760000014.0, 'ba', NULL, NULL, NULL, NULL, NULL, NULL, NULL, 0, 0);
INSERT INTO atoms VALUES ('616a0236-9f0a-44aa-940f-e94a3763ff35', '6d2fcfb3-ea78-4a9d-806b-4e1129fa3497', 'question', 'Кто отвечает за склад?', 'Кто отвечает за склад?', 'pending', NULL, NULL, 1760000016.0, 'ba', 1760000016.0, 'ba', NULL, NULL, NULL, NULL, NULL, NULL, NULL, 0, 0);
INSERT INTO evidence VALUES ('bb2b0f9e-0350-496c-be1a-862a837a4cef', '7acbff24-a8a6-4fa0-8cb0-75636f544c64', '47298153-aa4c-4f86-bc43-5a068b52225d', 1, NULL, NULL, 'сорок в день', 1760000014.0);
INSERT INTO evidence VALUES ('68a6341d-73ff-454b-9eac-90bc76569181', '616a0236-9f0a-44aa-940f-e94a3763ff35', '47298153-aa4c-4f86-bc43-5a068b52225d', 0, NULL, NULL, 'Расскажите', 1760000016.0);
INSERT INTO materials VALUES ('47298153-aa4c-4f86-bc43-5a068b52225d', 'meeting', NULL, NULL, NULL, 1, NULL, NULL);
INSERT INTO materials VALUES ('393412a3-1eca-4a0a-8abc-de2759a2aaf8', 'note', NULL, NULL, 47, 1, NULL, NULL);
INSERT INTO whispers VALUES ('38e0c369-bb60-4031-8dcb-bcaa4b6ec669', 'remind', 'позвонить Ирине', 'Позвонить Ирине', 'напомни позвонить Ирине', 'w1/mic.wav', 1760100000.0, NULL, NULL, NULL, NULL, 1760000022.0, 1760000022.0, NULL);
