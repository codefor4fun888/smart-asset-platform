-- SmartVault AI: migration 002, authentication gateway (reviewed revision).
-- Run with psql -X -v ON_ERROR_STOP=1 -f ... as the schema owner.
-- No existing assets are deleted, changed, or assigned by this migration.
BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TABLE public.users (
    id UUID PRIMARY KEY,
    first_name TEXT NOT NULL CHECK (char_length(btrim(first_name)) BETWEEN 1 AND 100),
    last_name TEXT NOT NULL CHECK (char_length(btrim(last_name)) BETWEEN 1 AND 100),
    email TEXT NOT NULL UNIQUE CHECK (email = lower(btrim(email)) AND char_length(email) BETWEEN 3 AND 254),
    password_hash TEXT NOT NULL CHECK (password_hash <> ''),
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'pending_admin', 'admin')),
    email_verified_at TIMESTAMPTZ,
    totp_secret_ciphertext TEXT,
    totp_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    last_totp_step BIGINT CHECK (last_totp_step >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login_at TIMESTAMPTZ,
    last_logout_at TIMESTAMPTZ,
    CHECK (NOT totp_enabled OR (totp_secret_ciphertext IS NOT NULL AND email_verified_at IS NOT NULL)),
    CHECK (last_totp_step IS NULL OR totp_secret_ciphertext IS NOT NULL)
);

CREATE TABLE public.auth_sessions (
    token_hash TEXT PRIMARY KEY CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    user_id UUID REFERENCES public.users(id) ON DELETE CASCADE,
    stage TEXT NOT NULL DEFAULT 'anonymous'
        CHECK (stage IN ('anonymous', 'password_verified', 'authenticated')),
    csrf_token_hash TEXT NOT NULL CHECK (csrf_token_hash ~ '^[0-9a-f]{64}$'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    CHECK (expires_at > created_at),
    CHECK ((stage = 'anonymous' AND user_id IS NULL) OR
           (stage IN ('password_verified', 'authenticated') AND user_id IS NOT NULL))
);
CREATE INDEX auth_sessions_user_idx ON public.auth_sessions(user_id);
CREATE INDEX auth_sessions_expiry_idx ON public.auth_sessions(expires_at);

CREATE TABLE public.auth_tokens (
    token_hash TEXT PRIMARY KEY CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL CHECK (purpose IN ('email_verification', 'password_reset')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    CHECK (expires_at > created_at)
);
CREATE INDEX auth_tokens_user_purpose_idx ON public.auth_tokens(user_id, purpose);
CREATE INDEX auth_tokens_expiry_idx ON public.auth_tokens(expires_at);

-- Small persistent rate limiter; application uses an atomic upsert and expiry.
CREATE TABLE public.auth_rate_limits (
    scope TEXT NOT NULL CHECK (scope IN ('register', 'login', 'totp', 'password_reset', 'email_verification')),
    key_hash TEXT NOT NULL CHECK (key_hash ~ '^[0-9a-f]{64}$'),
    window_started_at TIMESTAMPTZ NOT NULL,
    attempts INTEGER NOT NULL CHECK (attempts > 0),
    PRIMARY KEY (scope, key_hash)
);

-- Nullable until the trusted operator explicitly assigns legacy assets.
-- Existing app/worker SQL remains compatible during rollout.
ALTER TABLE public.assets ADD COLUMN owner_id UUID REFERENCES public.users(id) ON DELETE RESTRICT;
CREATE INDEX assets_owner_created_idx ON public.assets(owner_id, created_at DESC);

COMMIT;
