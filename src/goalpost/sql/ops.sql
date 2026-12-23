-- Records the agent cannot reach: what it did, what it proposed, and what people decided.
create schema if not exists ops;

create table if not exists ops.audit (
    id bigint generated always as identity primary key,
    run_id text not null,
    at timestamptz not null default now(),
    tool text not null,
    arguments jsonb not null,
    outcome text not null check (outcome in ('ok', 'refused', 'error')),
    result jsonb not null
);

create table if not exists ops.campaign (
    id int generated always as identity primary key,
    run_id text not null,
    name text not null,
    reason text not null,
    segment_sql text not null,
    evidence bigint[] not null,
    holdout numeric not null,
    status text not null default 'waiting' check (status in ('waiting', 'approved', 'rejected')),
    decided_by text,
    decided_at timestamptz,
    created_at timestamptz not null default now(),
    check ((status = 'waiting') = (decided_by is null))
);

create table if not exists ops.campaign_member (
    campaign_id int not null references ops.campaign,
    account_id int not null,
    arm text check (arm in ('contact', 'holdout')),
    primary key (campaign_id, account_id)
);

create or replace function ops.refuse_change() returns trigger language plpgsql as $$
begin
    raise exception 'the audit log can only be added to';
end $$;

create or replace trigger audit_is_append_only
before update or delete or truncate on ops.audit
for each statement execute function ops.refuse_change();
