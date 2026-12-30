-- Curseur de synchronisation, une ligne par source Google.
-- La sync repart de last_event_at (moins une marge, le journal d'audit arrive en retard)
-- au lieu de relire une fenêtre fixe. Le curseur n'avance que si la source a été lue en entier.
create table if not exists sync_state (
    source        text primary key check (source in ('admin_audit', 'drive_activity')),
    last_event_at timestamptz,
    last_run_at   timestamptz,
    last_status   text check (last_status in ('ok', 'error')),
    last_error    text,
    events_read   integer
);

-- Le dashboard relit souvent "l'activité réelle des derniers jours" : index sur la date.
create index if not exists activity_events_occurred on activity_events (occurred_at);

-- Sur une base qui a déjà des données, on démarre le curseur au dernier événement connu
-- (sinon la première synchro relirait 30 jours). Sur une base vide, ça n'insère rien.
insert into sync_state (source, last_event_at, last_status)
select source, max(occurred_at), 'ok' from activity_events
where source in ('admin_audit', 'drive_activity')
group by source
on conflict (source) do nothing;
