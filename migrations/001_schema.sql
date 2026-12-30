-- Schéma de départ. Écrit en "if not exists" : il passe sur une base vide (Docker, CI)
-- comme sur la base Supabase qui existait déjà avant les migrations.

create table if not exists clients (
    id          bigint generated always as identity primary key,
    name        text not null unique,
    monthly_fee numeric
);

create table if not exists people (
    email              text primary key,
    full_name          text not null,
    role               text,
    loaded_hourly_cost numeric not null default 0   -- coût complet : salaire + charges
);

create table if not exists documents (
    file_id     text primary key,                    -- id Google Drive
    name        text not null,
    mime_type   text,
    folder_path text,
    client_id   bigint references clients(id),
    attribution text check (attribution in ('dossier', 'partage', 'titre')),
    web_url     text,
    created_at  timestamptz,
    synced_at   timestamptz not null default now()
);

-- Une ligne par action Google, telle qu'elle arrive. La contrainte unique rend l'ingestion
-- idempotente : relire deux fois la même fenêtre ne crée pas de doublon (on conflict do nothing).
create table if not exists activity_events (
    id          bigint generated always as identity primary key,
    source      text not null check (source in ('admin_audit', 'drive_activity', 'revision', 'synthetic')),
    file_id     text not null,
    actor_email text not null,
    event_type  text not null check (event_type in ('view', 'edit', 'comment', 'create', 'other')),
    occurred_at timestamptz not null,
    raw         jsonb,
    ingested_at timestamptz not null default now(),
    unique (source, file_id, actor_email, event_type, occurred_at)
);
create index if not exists activity_events_file on activity_events (file_id);
create index if not exists activity_events_actor_time on activity_events (actor_email, occurred_at);

-- Sessions calculées avec les réglages par défaut. Le dashboard recalcule en direct,
-- cette table sert aux requêtes SQL et à la vue time_by_client.
create table if not exists work_sessions (
    id           bigint generated always as identity primary key,
    actor_email  text not null,
    file_id      text not null,
    started_at   timestamptz not null,
    ended_at     timestamptz not null,
    minutes      numeric not null,
    event_count  integer not null,
    has_edit     boolean not null,
    confidence   text not null check (confidence in ('high', 'medium', 'low')),
    algo_version text not null,
    dataset      text not null default 'real' check (dataset in ('real', 'synthetic')),
    computed_at  timestamptz not null default now()
);
create index if not exists work_sessions_actor on work_sessions (actor_email, started_at);
create index if not exists work_sessions_dataset on work_sessions (dataset, started_at);

-- Vérité terrain : les sessions réellement faites (chronométrées ou simulées), pour mesurer l'erreur.
create table if not exists ground_truth_sessions (
    id          bigint generated always as identity primary key,
    dataset     text not null check (dataset in ('real', 'synthetic')),
    actor_email text not null,
    file_id     text not null,
    started_at  timestamptz not null,
    ended_at    timestamptz not null,
    created_at  timestamptz not null default now(),
    unique (dataset, actor_email, file_id, started_at)
);
create index if not exists ground_truth_dataset on ground_truth_sessions (dataset, started_at);

create or replace view time_by_client as
select coalesce(c.name, 'Non attribué') as client,
       s.actor_email,
       round(sum(s.minutes) / 60.0, 2) as hours,
       round(sum(s.minutes) / 60.0 * max(p.loaded_hourly_cost), 2) as cost
from work_sessions s
left join documents d on d.file_id = s.file_id
left join clients c on c.id = d.client_id
left join people p on p.email = s.actor_email
group by 1, 2;
