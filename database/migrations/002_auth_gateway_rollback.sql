-- SmartVault AI: rollback migration 002 ONLY before authentication is in use.
-- Prefer rolling back application revisions while retaining additive schema.
-- Run as schema owner with psql -X -v ON_ERROR_STOP=1 -f ... .
BEGIN;
SET LOCAL lock_timeout = '5s';
LOCK TABLE public.assets, public.users, public.auth_sessions, public.auth_tokens, public.auth_rate_limits IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.assets WHERE owner_id IS NOT NULL)
        OR EXISTS (SELECT 1 FROM public.users)
        OR EXISTS (SELECT 1 FROM public.auth_sessions)
        OR EXISTS (SELECT 1 FROM public.auth_tokens)
        OR EXISTS (SELECT 1 FROM public.auth_rate_limits) THEN
        RAISE EXCEPTION 'Rollback refused: authentication or ownership data exists. Keep schema and roll back code instead.';
    END IF;
END $$;
DROP INDEX public.assets_owner_created_idx;
ALTER TABLE public.assets DROP COLUMN owner_id;
DROP TABLE public.auth_rate_limits;
DROP TABLE public.auth_tokens;
DROP TABLE public.auth_sessions;
DROP TABLE public.users;
COMMIT;
