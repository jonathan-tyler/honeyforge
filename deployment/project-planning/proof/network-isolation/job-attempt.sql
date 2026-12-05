WITH attempts AS (
  SELECT id, active_job_id, job_class, finished_at, error
  FROM good_job_executions
  WHERE active_job_id = :'job_id'::uuid
)
SELECT CASE
  WHEN (SELECT count(*) FROM attempts) > 1 THEN 'invalid'
  ELSE COALESCE((
    SELECT CASE
      WHEN attempt.job_class IS DISTINCT FROM 'IsolationProofJob'
        OR attempt.error IS NOT NULL THEN 'invalid'
      WHEN attempt.finished_at IS NOT NULL THEN
        CASE WHEN EXISTS (
          SELECT FROM good_jobs AS job
          WHERE job.active_job_id = attempt.active_job_id
            AND job.finished_at IS NOT NULL
            AND job.error IS NULL
        ) THEN concat_ws('|', 'finished', attempt.active_job_id, attempt.id)
          ELSE 'invalid'
        END
      ELSE COALESCE((
        -- A pending execution row is not evidence that ActiveJob entered perform.
        -- Require one matching live sleep, not the last query of an idle backend.
        SELECT concat_ws('|', 'active', attempt.active_job_id, attempt.id, backend.pid,
          extract(epoch FROM backend.backend_start), extract(epoch FROM backend.query_start))
        FROM pg_stat_activity AS backend
        WHERE backend.datname = current_database()
          AND backend.usename = 'openproject'
          AND backend.client_addr = '192.0.2.2'::inet
          AND backend.state = 'active'
          AND backend.wait_event_type = 'Timeout'
          AND backend.wait_event = 'PgSleep'
          AND backend.query = concat(
            'SELECT pg_sleep(20) /* isolation-proof ', attempt.active_job_id, ' ', attempt.id, ' */'
          )
      ), 'waiting')
    END
    FROM attempts AS attempt
  ), 'waiting')
END;
