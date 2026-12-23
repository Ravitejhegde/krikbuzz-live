-- Krikbuzz Live database. Safe to run many times: every statement is idempotent.

create table if not exists users (
    id            bigserial primary key,
    email         text not null unique,          -- always stored in lower case
    name          text not null,
    password_hash text not null,
    role          text not null default 'fan' check (role in ('fan', 'admin')),
    created_at    timestamptz not null default now()
);

-- One row per match. `run` counts how many times the match has looped.
-- `last_seq` is the sequence number of the newest ball; the row is locked
-- whenever a ball is added, so seq never skips or repeats.
create table if not exists matches (
    id          text primary key,
    title       text not null,
    mode        text not null check (mode in ('auto', 'manual')),
    run         int not null default 0,
    last_seq    bigint not null default 0,
    status      text not null default 'scheduled',
    state       jsonb not null default '{}'::jsonb,
    updated_at  timestamptz not null default now()
);

-- Every delivery ever bowled. `data` is the ball exactly as sent to fans.
create table if not exists balls (
    match_id           text not null references matches(id),
    seq                bigint not null,
    run                int not null,
    innings            smallint not null,
    over_no            smallint not null,
    legal              boolean not null,
    data               jsonb not null,
    commentary         text,
    commentary_source  text,                     -- 'ai' or 'template'
    created_at         timestamptz not null default now(),
    primary key (match_id, seq)
);
create index if not exists balls_by_over on balls (match_id, run, innings, over_no);

-- One prediction per fan per over. The unique key blocks double predictions.
create table if not exists predictions (
    id           bigserial primary key,
    match_id     text not null references matches(id),
    run          int not null,
    user_id      bigint not null references users(id),
    innings      smallint not null,
    over_no      smallint not null,
    bucket       text not null check (bucket in ('0-5', '6-10', '11+')),
    status       text not null default 'open' check (status in ('open', 'scored', 'void')),
    runs_in_over int,
    points       int not null default 0,
    created_at   timestamptz not null default now(),
    scored_at    timestamptz,
    unique (match_id, run, user_id, innings, over_no)
);
create index if not exists predictions_open on predictions (match_id, run, innings, over_no) where status = 'open';
create index if not exists predictions_by_user on predictions (match_id, user_id);

create table if not exists chat_messages (
    id          bigserial primary key,
    match_id    text not null references matches(id),
    user_id     bigint not null references users(id),
    text        text not null,
    status      text not null check (status in ('checking', 'sent', 'blocked')),
    reason      text,
    at_seq      bigint not null,                -- newest ball when it was sent
    created_at  timestamptz not null default now()
);
create index if not exists chat_recent on chat_messages (match_id, id) where status = 'sent';
create index if not exists chat_by_user on chat_messages (user_id, created_at);

-- Wrong passwords, to slow down guessing. Keyed by email and client IP, so a
-- stranger cannot lock someone else (or the shared demo account) out.
create table if not exists login_failures (
    email text not null,
    ip    text not null,
    at    timestamptz not null default now()
);
create index if not exists login_failures_by_key on login_failures (email, ip, at);

create table if not exists innings_summaries (
    match_id    text not null references matches(id),
    run         int not null,
    innings     smallint not null,
    summary     jsonb not null,
    source      text not null,
    created_at  timestamptz not null default now(),
    primary key (match_id, run, innings)
);

-- LLM calls per day and feature, so all instances share one daily budget.
create table if not exists llm_usage (
    day      date not null,
    feature  text not null,
    calls    int not null default 0,
    failures int not null default 0,
    primary key (day, feature)
);

-- Questions asked, kept to check answers for made-up numbers.
create table if not exists ask_log (
    id          bigserial primary key,
    match_id    text not null,
    user_id     bigint,
    question    text not null,
    intent      text not null,
    router      text not null,                  -- 'rules' or 'ai'
    answer      text not null,
    at_seq      bigint not null,
    created_at  timestamptz not null default now()
);

-- Instances report themselves here every few seconds, for the status page.
create table if not exists instances (
    id           text primary key,
    connections  int not null default 0,
    is_leader    boolean not null default false,
    seen_at      timestamptz not null default now()
);

-- Wicket alerts (Web Push). One VAPID key pair for the whole site, made on first
-- start so every app server signs with it, and one row per browser that asked.
create table if not exists push_keys (
    id          int primary key default 1 check (id = 1),
    private_pem text not null,
    public_key  text not null
);
create table if not exists push_subscriptions (
    endpoint   text primary key,                -- the browser's address at its push service
    user_id    bigint not null references users(id) on delete cascade,
    match_id   text not null,
    p256dh     text not null,                   -- the browser's key: alerts are encrypted for it
    auth       text not null,
    created_at timestamptz not null default now()
);
create index if not exists push_subscriptions_by_match on push_subscriptions (match_id);
create index if not exists push_subscriptions_by_user on push_subscriptions (user_id, created_at);
